"""Create a ledger database, run the SQL controls, and score the answers."""
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

from .faults import plant
from .simulate import Ledger
from .world import TO_SGD

ROOT = Path(__file__).resolve().parent.parent
HARMLESS = {"in_flight", "holiday_delay"}
IDK = "insufficient_evidence"


def database(path=":memory:"):
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.executescript((ROOT / "sql/schema.sql").read_text(encoding="utf-8"))
    return con


def run_checks(con, version=1):
    """Version 1 is the frozen rule set behind the published results. Version 2 adds part payments,
    version 3 adds refunds netted out of a settlement."""
    con.executescript((ROOT / "sql/checks.sql").read_text(encoding="utf-8"))
    for view in ("check_unbalanced_events", "check_impossible_disputes"):
        bad = con.execute(f"SELECT COUNT(*) FROM {view}").fetchone()[0]
        if bad:
            raise ValueError(f"{view}: {bad} rows; fix the ledger before investigating balances")
    for v in range(2, version + 1):
        con.executescript((ROOT / f"sql/checks_v{v}.sql").read_text(encoding="utf-8"))


def make_case(seed, path=":memory:", faults=True, memos=True, version=1):
    """Returns (connection, answer key). The key never enters the database.

    memos=False blanks the partner's notes, a harder test. Without its note a part
    payment looks like any other short payment, so the right answer becomes
    'insufficient_evidence'.
    """
    ledger = Ledger(seed).build()
    if faults:
        plant(ledger)
    if not memos:
        for line in ledger.lines.values():
            line["memo"] = None
        ledger.truth = {k: (IDK if c == "partial_settlement" else c, i) for k, (c, i) in ledger.truth.items()}
    con = database(path)
    ledger.write(con)
    run_checks(con, version)
    return con, ledger.answer_key()


def sql_answers(con):
    """SQL on its own must say 'I don't know' for anything it has no rule for."""
    return {i: IDK if c == "unexplained" else c
            for i, c in con.execute("SELECT item_id, cause FROM classified")}


def score(results):
    """results: list of (answer key, answers) pairs, one per ledger."""
    t = defaultdict(float)
    by_cause = defaultdict(lambda: [0, 0])
    by_ccy = defaultdict(lambda: [0, 0])
    for key, ans in results:
        incidents = defaultdict(list)
        for item, k in key.items():
            got, want = ans.get(item, IDK), k["cause"]
            ok = got == want
            by_cause[want][0] += ok
            by_cause[want][1] += 1
            t["items"] += 1
            t["correct"] += ok
            if want in HARMLESS:
                t["harmless"] += 1
                t["false_alarms"] += got not in HARMLESS
            else:
                incidents[k["incident"]].append(ok)
                t["missed"] += got in HARMLESS
                money = abs(k["balance"])
                right = money if ok and want != IDK else 0
                by_ccy[k["currency"]][0] += right
                by_ccy[k["currency"]][1] += money
            if got == IDK:
                t["idk_said"] += 1
                t["idk_right"] += want == IDK
            elif not ok:
                t["wrong_cause"] += 1       # confident and wrong
        t["incidents"] += len(incidents)
        t["incidents_solved"] += sum(all(v) for v in incidents.values())
    minor = {"SGD": 100, "MYR": 100, "JPY": 1}
    sgd = [sum(v[i] / minor[c] * TO_SGD[c] for c, v in by_ccy.items()) for i in (0, 1)]
    return dict(ledgers=len(results), **{k: int(v) for k, v in t.items()},
                item_accuracy=t["correct"] / t["items"] if t["items"] else None,
                incident_accuracy=t["incidents_solved"] / t["incidents"] if t["incidents"] else None,
                stuck_sgd=round(sgd[1]), explained_sgd=round(sgd[0]),
                share_explained=sgd[0] / sgd[1] if sgd[1] else None,
                idk_precision=t["idk_right"] / t["idk_said"] if t["idk_said"] else None,
                by_cause={k: v for k, v in sorted(by_cause.items())},
                by_currency_minor=dict(by_ccy))


def holiday_effect(con):
    """Late flags with a weekday-only calendar, compared with the real one."""
    sql = """SELECT COUNT(*) FROM open_items_due i JOIN classified c USING (item_id), as_of a
             WHERE c.cause IN ('in_flight','holiday_delay') AND i.{} < a.day"""
    return tuple(con.execute(sql.format(c)).fetchone()[0] for c in ("due_ignoring_holidays", "due_on"))


def save(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
