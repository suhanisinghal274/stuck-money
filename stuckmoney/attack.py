"""Feed the evidence check claims that are known to be false and count how many get through.

Every claim has the right amount and a tie-out that agrees, so only the evidence can give it away.
"""
from collections import Counter

from .investigate import CAUSES, IDK, OFFSETTING, ReadOnly, review
from .pipeline import make_case


def false_claims(con, key):
    """Yields (kind, items, finding). Real quotes are used wherever the ledger has one."""
    stuck = [r[0] for r in con.execute("SELECT item_id FROM classified WHERE cause = 'unexplained' ORDER BY 1")]
    lines = con.execute("SELECT line_id, reference, memo FROM partner_lines WHERE memo IS NOT NULL ORDER BY 1").fetchall()
    notices = con.execute("SELECT notice_id, body FROM partner_notices ORDER BY 1").fetchall()

    def claim(ids, cause, evidence, sql=""):
        total = sum(key[i]["balance"] for i in ids)
        return ({i: dict(balance_minor=key[i]["balance"], currency=key[i]["currency"]) for i in ids},
                dict(item_ids=ids, variance_amount_minor=total, evidenced_cause=cause, suspected_cause="", explanation="x",
                     evidence=[dict(record_id=r, quote=q) for r, q in evidence],
                     tie_out_sql=sql or f"SELECT {total} + 0 * COUNT(*) FROM payments"))

    for item in stuck:
        own = [(i, m) for i, ref, m in lines if ref == item.split("|")[2]]
        other = [(i, m) for i, ref, m in lines if ref != item.split("|")[2]]
        for cause in CAUSES:
            if cause in OFFSETTING | {IDK, "other", key[item]["cause"]}:
                continue
            yield "no quote", *claim([item], cause, [])
            yield "invented quote", *claim([item], cause, [("ln_00000000", cause.replace("_", " "))])
            for e in other:
                yield "quote about another payment", *claim([item], cause, [e])
            for e in notices:
                yield "general notice", *claim([item], cause, [e])
            for e in own:
                yield "right payment, wrong meaning", *claim([item], cause, [e])
    groups = {}
    for item in stuck:
        if key[item]["cause"] in OFFSETTING:
            groups.setdefault(key[item]["incident"], []).append(item)
    for ids in groups.values():
        for cause in OFFSETTING - {key[ids[0]]["cause"]}:
            yield "offsets to zero, wrong cause", *claim(ids, cause, [])


def attack(seeds, check=review):
    tried, passed = Counter(), Counter()
    for seed in seeds:
        con, key = make_case(seed)
        db = ReadOnly(con)
        for kind, items, finding in list(false_claims(con, key)):
            tried[kind] += 1
            passed[kind] += bool(check(db, [finding], items)[0])
    return {k: dict(false_claims=tried[k], accepted=passed[k]) for k in tried}
