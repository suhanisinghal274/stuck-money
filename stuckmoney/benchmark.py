"""Time the SQL controls on a ledger of about a million entries."""
import re
import time

from . import faults
from .pipeline import ROOT, database, sql_answers, score
from .simulate import Ledger

# refund_netted is left out: its planter compares every refund with every payment.
PLANTED = [*faults.RULED, faults.combined_settlement, faults.partial_settlement, faults.no_evidence]


def benchmark(per_day, path):
    clock = time.perf_counter
    ledger = Ledger(1).build(per_day=per_day)
    for fault in PLANTED:
        fault(ledger)
    con = database(path)
    ledger.write(con)
    count = lambda t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    rows = {t: count(t) for t in ("payments", "ledger_entries", "partner_lines", "producer_events")}

    # Each statement is timed as it runs. A view costs nothing until it is read, so the
    # checks are also read one at a time; run_checks itself reads them once, together.
    sql = re.sub(r"--.*", "", (ROOT / "sql/checks.sql").read_text(encoding="utf-8"))
    steps, start = {}, clock()
    for statement in filter(str.strip, sql.split(";")):
        t = clock()
        con.execute(statement)
        if "CREATE VIEW" not in statement:
            steps[re.search(r"CREATE \w+ (\w+)", statement)[1]] = round(clock() - t, 2)
    for view in ("check_unbalanced_events", "check_impossible_disputes"):
        t = clock()
        if count(view):
            raise ValueError(view)
        steps[view] = round(clock() - t, 2)
    total = round(clock() - start, 1)
    con.commit()
    checks = {}
    for (view,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'view'").fetchall():
        t = clock()
        n = count(view)
        checks[view] = dict(seconds=round(clock() - t, 2), rows=n)
    s = score([(ledger.answer_key(), sql_answers(con))])
    return dict(rows=rows, open_items=count("open_items"), seconds_all_checks=total, steps=steps, checks=checks,
                wrong_cause=s.get("wrong_cause", 0), false_alarms=s.get("false_alarms", 0), by_cause=s["by_cause"])
