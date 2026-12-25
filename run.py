"""Command line entry point. Run `python run.py --help`."""
import argparse
import csv
import json
import time
from pathlib import Path

from stuckmoney.pipeline import (ROOT, database, holiday_effect, make_case, run_checks, save, score,
                                 sql_answers)

TEST = range(1001, 1021)      # not looked at until sql/checks.sql was frozen
TEST_V2 = range(1021, 1041)   # not looked at until sql/checks_v2.sql was frozen
TEST_V3 = range(1056, 1076)   # not looked at until sql/checks_v3.sql was frozen
RUNS = ROOT / "results/claude_runs.json"


def demo(a):
    con, _ = make_case(a.seed, ROOT / "build/demo.db")
    print(f"Ledger {a.seed}, as of {con.execute('SELECT day FROM as_of').fetchone()[0]}. Saved to build/demo.db\n")
    print(f"{'cause':<24}{'currency':<10}{'items':>6}{'net (minor)':>16}{'oldest late':>13}")
    for r in con.execute("""SELECT cause, currency, COUNT(*), SUM(balance_minor), MAX(days_late)
                            FROM classified GROUP BY 1,2 ORDER BY cause IN ('in_flight','holiday_delay'), 1, 2"""):
        print(f"{r[0]:<24}{r[1]:<10}{r[2]:>6}{r[3]:>16,}{max(r[4], 0):>12}d")


def test_sql(a):
    results, naive, real, t = [], 0, 0, time.perf_counter()
    for s in TEST:
        con, key = make_case(s)
        results.append((key, sql_answers(con)))
        n, r = holiday_effect(con)
        naive, real = naive + n, real + r
    out = score(results)
    out.update(false_late_without_holidays=naive, false_late_with_holidays=real,
               seconds_per_ledger=round((time.perf_counter() - t) / len(TEST), 2))
    save(ROOT / "results/sql_only.json", out)
    show("SQL only", out)
    print(f"  late flags on healthy items: {naive} ignoring holidays, {real} with the holiday calendar")


def test_new_rule(a):
    """Does a new rule help, and what does it do when the partner's notes are missing?"""
    new, cause, fresh = a.rule
    out = {}
    for name, memos in (("with_notes", True), ("without_notes", False)):
        out[name] = {}
        for v in (new - 1, new):
            results = []
            for s in ([*range(1, 21)] if a.dev else fresh):
                con, key = make_case(s, memos=memos, version=v)
                results.append((key, sql_answers(con)))
            out[name][f"v{v}"] = score(results)
            show(f"{name.replace('_', ' ')}, version {v}", out[name][f"v{v}"])
            print(f"  {cause:<27} {out[name][f'v{v}']['by_cause'].get(cause, 'none labelled')}")
    if not a.dev:
        save(ROOT / f"results/sql_v{new}.json", out)


def claude(a):
    import anthropic
    from stuckmoney.investigate import MODEL, investigate
    runs = json.loads(RUNS.read_text(encoding="utf-8")) if RUNS.exists() else {}
    client, spent = anthropic.Anthropic(), 0.0
    for s in list(TEST)[:a.ledgers]:
        if str(s) in runs:
            continue
        if spent >= a.budget:
            print(f"Stopped at the ${a.budget} budget.")
            break
        con, _ = make_case(s)
        answers, log = investigate(con, client, max_usd=min(1.0, a.budget - spent))
        spent += log["usd"]
        runs[str(s)] = dict(requested_model=MODEL, answers=answers, log=log)
        save(RUNS, runs)
        print(f"ledger {s}: {log['items']} items, {log['turns']} turns, ${log['usd']:.3f}, {log['status']}")
    compare(a)


def compare(a):
    """Same ledgers, same answer key: SQL alone against SQL plus Claude."""
    if not RUNS.exists():
        raise SystemExit("No Claude run yet. See notebooks/claude_run.ipynb.")
    runs = json.loads(RUNS.read_text(encoding="utf-8"))
    sql, both = [], []
    for s, r in runs.items():
        con, key = make_case(int(s))
        base = sql_answers(con)
        sql.append((key, base))
        both.append((key, {**base, **r["answers"]}))
    n = sum(r["log"]["items"] for r in runs.values())
    usd = sum(r["log"]["usd"] for r in runs.values())
    out = dict(ledgers=sorted(map(int, runs)), sql_only=score(sql), sql_plus_claude=score(both),
               investigated_items=n, usd=round(usd, 4), usd_per_100_items=round(100 * usd / n, 3) if n else None,
               seconds_per_ledger=round(sum(r["log"]["seconds"] for r in runs.values()) / len(runs), 1),
               forced_to_unknown=sum(r["log"].get("forced_to_unknown", 0) for r in runs.values()),
               not_submitted=sum(r["log"]["status"] not in ("submitted", "nothing_to_do") for r in runs.values()),
               models=sorted({m for r in runs.values() for m in r["log"]["models"]}))
    save(ROOT / "results/comparison.json", out)
    show("SQL only", out["sql_only"])
    show("SQL + Claude", out["sql_plus_claude"])
    print(f"  Claude: {n} items, ${usd:.2f} total, ${out['usd_per_100_items']} per 100 items, models {out['models']}")


def export(a):
    """Write test cases for Claude Code. The folders contain no answers."""
    from stuckmoney.offline import export_cases
    export_cases(range(a.first, a.first + a.ledgers), a.out, memos=not a.no_notes)
    print(f"Wrote {a.ledgers} cases to {a.out}. Give each START.md to a fresh Claude Code agent.")


def compare_code(a):
    """Re-score the saved Claude Code runs. The rounds are different tests, so they are never added up."""
    out = {}
    for name, memos in (("with_notes", True), ("without_notes", False),
                        ("round2_rerun", False), ("notes_fresh", True), ("unseen", False)):
        runs = json.loads((ROOT / f"results/claude_code_{name}.json").read_text(encoding="utf-8"))
        sql, both, only = [], [], []
        for s, r in runs.items():
            con, key = make_case(int(s), memos=memos)
            base = sql_answers(con)
            sql.append((key, base))
            both.append((key, {**base, **r["answers"]}))
            only.append(({i: key[i] for i in r["answers"]}, r["answers"]))
        out[name] = dict(ledgers=sorted(map(int, runs)), sql_only=score(sql), sql_plus_claude=score(both),
                         items_given_to_claude=score(only),
                         not_submitted=sum(r["log"]["status"] != "submitted" for r in runs.values()),
                         rejected_by_checks=sum(len(r["log"]["rejected"]) for r in runs.values()),
                         models=sorted({m for r in runs.values() for m in r["log"]["models"]}))
        c = out[name]["items_given_to_claude"]
        print(f"\n== {name.replace('_', ' ')}: Claude got {c['correct']} of {c['items']} unexplained items right")
        show("SQL only", out[name]["sql_only"])
        show("SQL + Claude", out[name]["sql_plus_claude"])
    save(ROOT / "results/claude_code_comparison.json", out)


def friend(a):
    """Score faults someone else planted. See friend/README.md."""
    from stuckmoney.simulate import Ledger
    ledger = Ledger(a.seed).build()
    con = database(ROOT / "build/friend.db")
    ledger.write(con)
    if a.start:
        print(f"Clean ledger {a.seed} written to build/friend.db. Now follow friend/README.md.")
        return
    con.executescript((ROOT / "friend/faults.sql").read_text(encoding="utf-8"))
    con.commit()
    run_checks(con)
    if a.blind:
        rows = con.execute("""SELECT item_id, balance_minor, currency, cause, detail FROM classified
                              WHERE cause NOT IN ('in_flight','holiday_delay') ORDER BY item_id""").fetchall()
        with open(ROOT / "results/friend_blind.csv", "w", encoding="utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows([("item_id", "balance_minor", "currency", "cause", "detail"), *rows])
        print(f"{len(rows)} items need attention. Answers saved to results/friend_blind.csv. The key was not read.")
        return
    key = ledger.answer_key()
    bal = {i: (b, c) for i, b, c in con.execute("SELECT item_id, balance_minor, currency FROM open_items")}
    with open(ROOT / "friend/key.csv", encoding="utf-8", newline="") as f:
        planted = {r["item_id"]: r for r in csv.DictReader(f)}
    unknown = [i for i in planted if i not in bal]
    if unknown:
        raise SystemExit(f"key.csv lists items that are not open: {unknown}")
    unlisted = [i for i in bal if i not in planted and i not in key]
    if unlisted:
        raise SystemExit(f"these new open items are not in key.csv: {unlisted}")
    truth = {i: dict(cause=planted[i]["cause"], incident=planted[i]["incident"], balance=b, currency=c)
             if i in planted else key[i] for i, (b, c) in bal.items()}
    answers, log = sql_answers(con), None
    if a.claude:
        import anthropic
        from stuckmoney.investigate import investigate
        extra, log = investigate(con, anthropic.Anthropic())
        answers.update(extra)
    out = score([(truth, answers)])
    save(ROOT / f"results/friend_{'claude' if a.claude else 'sql'}.json",
         dict(score=out, log=log, answers={i: [truth[i]["cause"], answers[i]] for i in planted}))
    show("Friend's faults", out)


def attack_check(a):
    """Count false claims the evidence check lets through."""
    from stuckmoney.attack import attack
    out = attack(range(1041, 1046))
    save(ROOT / "results/false_claims.json", out)
    for kind, n in out.items():
        print(f"{kind:<32}{n['accepted']:>5} of {n['false_claims']:>5} accepted")


def bench(a):
    """Time the SQL controls at scale."""
    from stuckmoney.benchmark import benchmark
    out = benchmark(a.per_day, ROOT / "build/bench.db")
    save(ROOT / "build/benchmark.json", out)
    print(json.dumps(out, indent=2))


def chart(a):
    from stuckmoney.chart import stuck_money
    con, _ = make_case(a.seed)
    (ROOT / "docs/stuck_money.svg").write_text(stuck_money(con, a.seed), encoding="utf-8")
    print("Wrote docs/stuck_money.svg")


def report(a):
    """Finance reports for one ledger, using every rule (version 3)."""
    from stuckmoney.reports import dashboard, run_reports, save_csv
    con, _ = make_case(a.seed, version=3)
    reports = run_reports(con)
    save_csv(reports, ROOT / "outputs")
    day = con.execute("SELECT day FROM as_of").fetchone()[0]
    (ROOT / "docs/dashboard.svg").write_text(dashboard(reports, a.seed, day), encoding="utf-8", newline="\n")
    for name, (_, rows) in reports.items():
        print(f"outputs/{name}.csv  {len(rows)} rows")
    print("docs/dashboard.svg")


def show(name, s):
    pct = lambda x: "n/a" if x is None else f"{x:.1%}"
    print(f"{name}: {s['ledgers']} ledgers, {s.get('items', 0)} open items\n"
          f"  incidents fully explained   {s.get('incidents_solved', 0)}/{s.get('incidents', 0)} ({pct(s['incident_accuracy'])})\n"
          f"  stuck money explained       SGD {s['explained_sgd']:,} of {s['stuck_sgd']:,} ({pct(s['share_explained'])})\n"
          f"  confident but wrong         {s.get('wrong_cause', 0)} items\n"
          f"  false alarms                {s.get('false_alarms', 0)} of {s.get('harmless', 0)} healthy items\n"
          f"  'I don't know' was right    {s.get('idk_right', 0)}/{s.get('idk_said', 0)} ({pct(s['idk_precision'])})")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    x = sub.add_parser("demo", help="build one ledger and list what is stuck")
    x.add_argument("--seed", type=int, default=1)
    x.set_defaults(fn=demo)
    sub.add_parser("test-sql", help="score the SQL controls on the held-out ledgers").set_defaults(fn=test_sql)
    for v, cause, what, fresh in ((2, "partial_settlement", "part-payment", TEST_V2),
                                  (3, "refund_netted", "netted-refund", TEST_V3)):
        x = sub.add_parser(f"test-sql-v{v}", help=f"score the added {what} rule on 20 fresh ledgers")
        x.add_argument("--dev", action="store_true", help="use development ledgers and save nothing")
        x.set_defaults(fn=test_new_rule, rule=(v, cause, fresh))
    x = sub.add_parser("claude", help="investigate unexplained items (needs an API key, costs money)")
    x.add_argument("--ledgers", type=int, default=20)
    x.add_argument("--budget", type=float, default=5.0, help="stop after this many US dollars")
    x.set_defaults(fn=claude)
    sub.add_parser("compare", help="re-score saved Claude runs").set_defaults(fn=compare)
    x = sub.add_parser("export-cases", help="write test cases to run through Claude Code")
    x.add_argument("out")
    x.add_argument("--first", type=int, default=1001)
    x.add_argument("--ledgers", type=int, default=5)
    x.add_argument("--no-notes", action="store_true", help="blank the partner's notes (harder)")
    x.set_defaults(fn=export)
    sub.add_parser("compare-code", help="re-score the saved Claude Code runs").set_defaults(fn=compare_code)
    sub.add_parser("attack", help="feed the evidence check false claims").set_defaults(fn=attack_check)
    x = sub.add_parser("benchmark", help="time the SQL controls on about a million ledger entries")
    x.add_argument("--per-day", type=int, default=1500, help="payments per rail per day")
    x.set_defaults(fn=bench)
    x = sub.add_parser("chart", help="redraw docs/stuck_money.svg")
    x.add_argument("--seed", type=int, default=1001)
    x.set_defaults(fn=chart)
    x = sub.add_parser("report", help="finance reports as CSV, plus the dashboard image")
    x.add_argument("--seed", type=int, default=1001)
    x.set_defaults(fn=report)
    x = sub.add_parser("friend", help="score faults planted by someone else")
    x.add_argument("--start", action="store_true", help="only write the clean ledger")
    x.add_argument("--blind", action="store_true", help="save the SQL answers without reading key.csv")
    x.add_argument("--claude", action="store_true")
    x.add_argument("--seed", type=int, default=5000)
    x.set_defaults(fn=friend)
    a = p.parse_args()
    a.fn(a)
