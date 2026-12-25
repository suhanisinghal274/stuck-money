"""Planted faults. Each one edits a clean Ledger the way a real incident would,
then records which clearing balances it leaves behind."""
from .simulate import UNMAPPED
from .world import MERCHANTS, RAILS, bps

PC = "partner_clearing"
NAMES = {m[0]: m[1] for m in MERCHANTS}


def _mark(L, cause, keys):
    L.incident_no += 1
    for k in keys:
        L.truth[k] = (cause, f"inc_{L.incident_no}")
        L.used.add(k[2])


def _settled(L, rail=None):
    """(line_id, payment_id) for settled payments no fault has touched."""
    return [(i, l["ref"]) for i, l in L.lines.items()
            if l["ref"] in L.payments and l["ref"] not in L.used
            and (rail is None or L.payments[l["ref"]]["rail"] == rail)]


def _drop_event(L, *producer_ids):
    gone = set(producer_ids)
    L.events = [e for e in L.events if e["producer_id"] not in gone]


def _drop_line(L, line_id):
    _drop_event(L, line_id)
    L.producers.pop(line_id)
    return L.lines.pop(line_id)


def _key(L, pid):
    return (PC, L.payments[pid]["business"], pid)


def _clean_file(L, min_lines=3):
    by = {}
    for i, l in L.lines.items():
        by.setdefault(l["file"], []).append((i, l["ref"]))
    ok = sorted(f for f, ls in by.items()
                if len(ls) >= min_lines and all(r in L.payments and r not in L.used for _, r in ls))
    f = L.rng.choice(ok)
    return f, by[f]


# ---- faults the SQL checks have a rule for ---------------------------------
def missing_partner_file(L):
    f, lines = _clean_file(L)
    _drop_event(L, *(i for i, _ in lines))
    for i, _ in lines:
        L.producers.pop(i)
        L.lines.pop(i)
    L.files.pop(f)
    _mark(L, "missing_partner_file", [_key(L, r) for _, r in lines])


def duplicate_partner_file(L):
    f, lines = _clean_file(L)
    for i, _ in lines:
        L.settle(i, producer=False)
    _mark(L, "duplicate_posting", [_key(L, r) for _, r in lines])


def missing_ledger_event(L):
    kinds = ("partner_settlement", "payout_confirmed", "refund_completed", "refund_failed")
    kind = L.rng.choice(kinds)
    pool = [e for e in L.events if e["kind"] == kind and e["ref"] not in L.used and e["business"] != UNMAPPED]
    if not pool:
        return missing_ledger_event(L)
    e = L.rng.choice(pool)
    L.events.remove(e)
    acct = next(l[0] for l in e["legs"] if l[0].endswith("_clearing"))
    _mark(L, "missing_ledger_event", [(acct, e["business"], e["ref"])])


def wrong_business(L):
    i, pid = L.rng.choice(_settled(L))
    e = next(e for e in L.events if e["producer_id"] == i)
    country = RAILS[e["rail"]][1]
    right = e["business"]
    e["business"] = L.rng.choice([m[0] for m in MERCHANTS if m[2] == country and m[0] != right])
    _mark(L, "wrong_business", [(PC, right, pid), (PC, e["business"], pid)])


def jpy_scale(L):
    i, pid = L.rng.choice(_settled(L, "jp_card"))
    e = next(e for e in L.events if e["producer_id"] == i)
    up = L.rng.random() < 0.5
    legs = [(a, s, m * 100 if up else m // 100) for a, s, m in e["legs"]]
    total = sum(m for _, s, m in legs if s == "debit")
    e["legs"] = [(a, s, total if a == PC else m) for a, s, m in legs if m]
    _mark(L, "currency_scale", [_key(L, pid)])


def fee_change(L):
    rail = L.rng.choice(["sg_card", "jp_card", "fpx"])
    dates = sorted({d for r, d in L.files.values() if r == rail})
    since = dates[-L.rng.randint(1, 3)]
    extra, hit = L.rng.choice([20, 35, 60]), []
    for i, pid in _settled(L, rail):
        ln = L.lines[i]
        more = bps(ln["gross"], extra)
        if L.files[ln["file"]][1] < since or not more:
            continue
        ln["fee"] += more
        ln["net"] -= more
        hit.append((i, pid))
    _drop_event(L, *(i for i, _ in hit))
    for i, _ in hit:
        L.settle(i)
    hit = [_key(L, pid) for _, pid in hit]
    if hit:
        _mark(L, "fee_change", hit)
        L.notices.append((since, f"{rail} partner", f"Revised pricing applies to settlements from {since}."))


def payout_total_wrong(L):
    confirmed = {e["ref"] for e in L.events if e["kind"] == "payout_confirmed"}
    pool = [e for e in L.events if e["kind"] == "payout_initiated" and e["ref"] not in L.used
            and len(L.payout_items[e["ref"]]) > 1
            and e["ref"] in confirmed]
    e = L.rng.choice(pool)
    short = e["legs"][0][2] - L.rng.choice(sorted(L.payout_items[e["ref"]].values()))
    e["legs"] = [(a, s, short) for a, s, _ in e["legs"]]
    L.payouts[e["ref"]]["amount"] = short
    kind, day, ref, acct, _ = L.producers[e["producer_id"]]
    L.producers[e["producer_id"]] = (kind, day, ref, acct, -short)
    _mark(L, "payout_total_wrong", [("payout_clearing", e["business"], e["ref"])])


def wrong_reference(L):
    i, pid = L.rng.choice(_settled(L))
    ln = _drop_line(L, i)
    if L.rng.random() < 0.5:
        bad = pid[:-3]                                   # truncated
    else:
        bad = pid[:5] + pid[6] + pid[5] + pid[7:]        # two characters swapped
        bad = bad if bad != pid else pid[:-3]
    L.settle(L.add_line(ln["file"], bad, ln["gross"]))
    _mark(L, "wrong_reference", [_key(L, pid), (PC, UNMAPPED, bad)])


# ---- faults with no SQL rule: these reach the investigator -----------------
def combined_settlement(L):
    groups = {}
    for i, pid in _settled(L):
        groups.setdefault((L.lines[i]["file"], L.payments[pid]["business"]), []).append((i, pid))
    pool = sorted(k for k, v in groups.items() if len(v) >= 2)
    k = L.rng.choice(pool)
    picked = groups[k][:3]
    total = sum(_drop_line(L, i)["gross"] for i, _ in picked)
    ref = "BATCH" + L.new_id("")[:6]
    L.settle(L.add_line(k[0], ref, total, memo=f"{len(picked)} TXN {NAMES[k[1]].upper()}"))
    _mark(L, "combined_settlement", [_key(L, p) for _, p in picked] + [(PC, UNMAPPED, ref)])


def refund_netted(L):
    done = {e["ref"]: e for e in L.events if e["kind"] == "refund_completed"}
    pool = [(r, i, pid) for r in done if r not in L.used
            for i, pid in _settled(L)
            if L.payments[pid]["business"] == done[r]["business"]
            and L.payments[pid]["rail"] == done[r]["rail"]
            and L.lines[i]["net"] > L.refunds[r]["amount"]
            and L.files[L.lines[i]["file"]][1] >= L.refunds[r]["day"]]
    if not pool:
        return
    r, i, pid = L.rng.choice(pool)
    amt, biz = L.refunds[r]["amount"], done[r]["business"]
    _drop_event(L, done[r]["producer_id"])
    L.producers.pop(done[r]["producer_id"])
    ln = _drop_line(L, i)
    new = L.add_line(ln["file"], pid, ln["gross"] - amt, memo="NET OF RFND", fee_base=ln["gross"])
    L.settle(new)
    _mark(L, "refund_netted", [_key(L, pid), ("refund_clearing", biz, r)])


def partial_settlement(L):
    i, pid = L.rng.choice(_settled(L))
    ln = _drop_line(L, i)
    part = ln["gross"] * L.rng.choice([40, 50, 60]) // 100
    L.settle(L.add_line(ln["file"], pid, part, memo="PART 1 OF 2"))
    _mark(L, "partial_settlement", [_key(L, pid)])


def no_evidence(L):
    """The records do not say why. The right answer is 'insufficient_evidence'."""
    i, pid = L.rng.choice(_settled(L))
    ln = _drop_line(L, i)
    if L.rng.random() < 0.5:
        short = ln["gross"] - L.rng.randint(1, max(1, ln["gross"] // 5))
        L.settle(L.add_line(ln["file"], pid, short))
    _mark(L, "insufficient_evidence", [_key(L, pid)])


RULED = [missing_partner_file, duplicate_partner_file, missing_ledger_event, wrong_business,
         jpy_scale, fee_change, payout_total_wrong, wrong_reference]
UNRULED = [combined_settlement, refund_netted, partial_settlement, no_evidence]


def plant(L):
    """File-level faults go first because they need an untouched file."""
    for f in RULED[:2]:
        if L.rng.random() < 0.7:
            f(L)
    for f in RULED[2:] + UNRULED:
        for _ in range(L.rng.choice([0, 1, 1, 2]) if f is not fee_change else L.rng.choice([0, 1])):
            f(L)
    # Notices that are true but explain nothing here. A careless investigator will blame them.
    day = L.as_of
    L.notices += [
        (day, "paynow partner", "Planned maintenance this weekend. No impact on settlement is expected."),
        (day, "fpx partner", "Reminder: some merchants may see delays during the festive period."),
        (day, "sg_card partner", "Our support portal has moved. Open queries raised before today are closed."),
    ]
    return L
