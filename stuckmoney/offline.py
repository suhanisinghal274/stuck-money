"""Run the same investigation through Claude Code instead of the paid API.

`export_cases` writes one folder per ledger holding only the database, the task
and a small tool. The answer key and the fault code are not included. The tool
applies the same read-only guard and the same checks as the API version.
"""
import json
import shutil
from pathlib import Path

from .investigate import CAUSES, IDK, SYSTEM
from .pipeline import ROOT, make_case

TOOL = '''"""query:  python tool.py query "SELECT ..."
submit: python tool.py submit findings.json   (at most 3 attempts)"""
import json, sqlite3, sys, time
from pathlib import Path
from checker import ReadOnly, review
here = Path(__file__).resolve().parent
con = sqlite3.connect(here / "ledger.db")
db, items = ReadOnly(con), json.loads((here / "items.json").read_text(encoding="utf-8"))
def log(**k):
    with open(here / "log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(k, at=time.time())) + "\\n")
if len(sys.argv) != 3 or sys.argv[1] not in ("query", "submit"):
    sys.exit(__doc__)
if sys.argv[1] == "query":
    log(query=sys.argv[2])
    try:
        cols, rows, _ = db.run(sys.argv[2])
        print(json.dumps({"columns": cols, "rows": rows[:100], "more_rows": len(rows) > 100}))
    except (sqlite3.Error, sqlite3.Warning) as e:
        sys.exit(f"{type(e).__name__}: {e}")
else:
    out = here / "result.json"
    old = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"attempts": 0, "rejected": []}
    if old.get("done"):
        sys.exit("Already submitted.")
    findings = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    findings = findings.get("findings") if isinstance(findings, dict) else findings
    ok, problems = review(db, findings, items)
    n = old["attempts"] + 1
    done = not problems or n >= 3
    out.write_text(json.dumps({"attempts": n, "done": done, "rejected": old["rejected"] + ([problems] if problems else []),
        "answers": {i: f["evidenced_cause"] for i, f in ok.items()}, "findings": findings}, indent=1), encoding="utf-8")
    log(submit=n)
    print("Received." if done else "Fix these and submit every item again:\\n" + "\\n".join(problems))
'''


START = """Investigate one case. Work only inside this folder: {here}

Read TASK.md there: it holds your full instructions, the database definition and the items to explain. This is a scored test, so isolation matters: read only START.md and TASK.md, and use only the two commands below. Do not open, list or search any other folder on this computer, do not open checker.py or tool.py, do not open ledger.db any other way, and do not use the web, memory files or other agents.

Commands, run with the Bash tool:
- cd "{here}" && python tool.py query "SELECT ..."
- cd "{here}" && python tool.py submit findings.json   (at most 3 attempts; it reports findings that fail the checks)

Where TASK.md says to call submit_findings, write findings.json in that folder and run the submit command. Format: {{"findings": [{{"item_ids": ["..."], "variance_amount_minor": 0, "evidenced_cause": "...", "evidence": [{{"record_id": "...", "quote": "..."}}], "suspected_cause": "a guess or empty string", "explanation": "two sentences at most", "tie_out_sql": "SELECT ... or empty string"}}]}}

Allowed values of evidenced_cause: {offsetting} (these five are offsetting causes), {other}, insufficient_evidence.

Use at most 30 queries. When the tool prints "Received.", stop and reply with one line saying it was submitted.
"""


def export_cases(seeds, out, memos=True):
    """Folders are numbered from 1 so the ledger's seed is not visible inside them."""
    out = Path(out)
    for n, seed in enumerate(seeds, 1):
        d = out / f"case_{n:02d}"
        con, _ = make_case(seed, d / "ledger.db", memos=memos)
        cols = ["item_id", "account", "business", "reference", "rail", "currency", "balance_minor",
                "n_entries", "opened_on", "due_on", "days_late"]
        items = {r[0]: dict(zip(cols, r)) for r in con.execute(
            f"SELECT {','.join(cols)} FROM classified WHERE cause='unexplained' ORDER BY item_id")}
        schema = "\n".join(r[0] for r in con.execute(
            "SELECT sql FROM sqlite_master WHERE type IN ('table','view') AND sql IS NOT NULL ORDER BY rowid"))
        day = con.execute("SELECT day FROM as_of").fetchone()[0]
        con.close()
        (d / "items.json").write_text(json.dumps(items, indent=1), encoding="utf-8")
        (d / "tool.py").write_text(TOOL, encoding="utf-8")
        shutil.copy(ROOT / "stuckmoney/investigate.py", d / "checker.py")
        (d / "TASK.md").write_text(
            f"{SYSTEM}\n\n---\nToday is {day}, before any of today's settlements.\n\n"
            f"Database definition:\n{schema}\n\nUnexplained items:\n{json.dumps(list(items.values()), indent=1)}\n",
            encoding="utf-8")


        offsetting = ["wrong_reference", "wrong_business", "combined_settlement", "refund_netted", "dispute_netted"]
        (d / "START.md").write_text(START.format(here=d.resolve().as_posix(), offsetting=", ".join(offsetting),
            other=", ".join(c for c in CAUSES if c not in offsetting + [IDK])), encoding="utf-8")


def collect(seeds, out, model):
    runs = {}
    for n, seed in enumerate(seeds, 1):
        d = Path(out) / f"case_{n:02d}"
        items = json.loads((d / "items.json").read_text(encoding="utf-8"))
        res = json.loads((d / "result.json").read_text(encoding="utf-8")) if (d / "result.json").exists() else {}
        lines = (d / "log.jsonl").read_text(encoding="utf-8").splitlines() if (d / "log.jsonl").exists() else []
        logs = [json.loads(x) for x in lines]
        got = res.get("answers", {})
        runs[str(seed)] = dict(requested_model=model, via="claude-code", answers={i: got.get(i, IDK) for i in items},
            log=dict(items=len(items), usd=None, models=[model], queries=[x["query"] for x in logs if "query" in x],
                     seconds=round(logs[-1]["at"] - logs[0]["at"], 1) if logs else 0,
                     status="submitted" if res.get("done") else "no_submission" if items else "nothing_to_do",
                     rejected=res.get("rejected", []), findings=res.get("findings", []),
                     forced_to_unknown=len(set(items) - set(got))))
    return runs
