"""Build a clean ledger, plant faults in it, and return the answer key separately.

The key is never written into the database, so neither the SQL checks nor the
investigator can read it.
"""
import random
from collections import defaultdict
from datetime import timedelta

from .world import (D, DECIMALS, HOLIDAYS, MERCHANTS, PRICES, RAILS, SLA, add_days, bps, is_business)

AS_OF_CHOICES = ["2026-10-28", "2026-11-04", "2026-11-10", "2026-11-11"]
UNMAPPED = "UNMAPPED"


class Ledger:
    def __init__(self, seed, as_of=None):
        self.rng = random.Random(seed)
        self.as_of = D(as_of or self.rng.choice(AS_OF_CHOICES))
        self.payments, self.refunds, self.disputes = {}, {}, {}
        self.payouts, self.payout_items = {}, defaultdict(dict)
        self.files, self.lines, self.notices = {}, {}, []
        self.events = []            # ledger events
        self.producers = {}         # upstream events
        self.truth = {}             # (account, business, reference) -> (cause, incident)
        self.used = set()           # references already involved in a fault
        self.incident_no = 0
        self._ids = set()

    # ---- building blocks -------------------------------------------------
    def new_id(self, prefix):
        while True:
            x = prefix + "".join(self.rng.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=8))
            if x not in self._ids:
                self._ids.add(x)
                return x

    def post(self, producer_id, kind, day, ref, business, rail, legs, producer=True):
        """legs: (account, 'debit'|'credit', amount). Accounts ending _clearing must net to zero."""
        ccy = RAILS[rail][0]
        legs = [leg for leg in legs if leg[2]]
        ev = dict(event_id=self.new_id("ev_"), producer_id=producer_id, kind=kind, day=day,
                  ref=ref, business=business, rail=rail, ccy=ccy, legs=legs)
        self.events.append(ev)
        if producer:
            acct, sign, amt = next(l for l in legs if l[0].endswith("_clearing"))
            self.producers[producer_id] = (kind, day, ref, acct, amt if sign == "debit" else -amt)
        return ev

    def settle(self, line_id, producer=True):
        """Post one partner line. The booking uses the contracted fee, not the one charged."""
        ln = self.lines[line_id]
        rail, day = self.files[ln["file"]]
        pay = self.payments.get(ln["ref"])
        fee = bps(ln["fee_base"], RAILS[rail][3])
        return self.post(line_id, "partner_settlement", day, ln["ref"],
                         pay["business"] if pay else UNMAPPED, rail,
                         [("bank_cash", "debit", ln["net"]), ("partner_cost", "debit", fee),
                          ("partner_clearing", "credit", ln["net"] + fee)], producer)

    def add_line(self, file_id, ref, gross, memo=None, extra_fee=0, fee_base=None):
        rail = self.files[file_id][0]
        base = gross if fee_base is None else fee_base
        fee = bps(base, RAILS[rail][3]) + extra_fee
        lid = self.new_id("ln_")
        self.lines[lid] = dict(file=file_id, ref=ref, gross=gross, fee=fee, net=gross - fee,
                               memo=memo, fee_base=base)
        return lid

    # ---- clean ledger ----------------------------------------------------
    def build(self, days=28, per_day=8):
        rng, asof = self.rng, self.as_of
        start = asof - timedelta(days=days)
        for i in range(days):
            day = start + timedelta(days=i)
            for rail, (ccy, country, *_r) in RAILS.items():
                shops = [m[0] for m in MERCHANTS if m[2] == country]
                for _ in range(rng.randint(per_day - 3, per_day + 3)):
                    gross = rng.choice(PRICES[ccy]) * rng.choice([1, 1, 1, 2, 3])
                    pid = self.new_id("py_")
                    fee = bps(gross, RAILS[rail][4])
                    self.payments[pid] = dict(business=rng.choice(shops), rail=rail, ccy=ccy,
                                              gross=gross, fee=fee, day=day)
                    self.post("ch_" + pid[3:], "charge", day, pid, self.payments[pid]["business"], rail,
                              [("partner_clearing", "debit", gross),
                               ("merchant_payable", "credit", gross - fee), ("fee_revenue", "credit", fee)])
        self._settlements()
        self._payouts()
        self._refunds_and_disputes()
        return self

    def due(self, account, rail, day, holidays=True):
        n, kind = SLA[account][rail]
        return add_days(RAILS[rail][1], day, n, kind, holidays)

    def _settlements(self):
        for pid, p in self.payments.items():
            due = self.due("partner_clearing", p["rail"], p["day"])
            if due < self.as_of:
                fid = f"file_{p['rail']}_{due:%Y%m%d}"
                self.files.setdefault(fid, (p["rail"], due))
                self.settle(self.add_line(fid, pid, p["gross"]))

    def _payouts(self):
        groups = defaultdict(list)
        for pid, p in self.payments.items():
            n, kind = RAILS[p["rail"]][5]
            country = RAILS[p["rail"]][1]
            day = add_days(country, p["day"], n, kind)
            while not is_business(country, day):
                day += timedelta(days=1)
            if day < self.as_of:
                groups[(p["business"], p["rail"], day)].append(pid)
        for (biz, rail, day), pids in groups.items():
            poid = self.new_id("po_")
            self.payout_items[poid] = {q: self.payments[q]["gross"] - self.payments[q]["fee"] for q in pids}
            total = sum(self.payout_items[poid].values())
            self.payouts[poid] = dict(business=biz, rail=rail, amount=total, day=day)
            self.post("pi_" + poid[3:], "payout_initiated", day, poid, biz, rail,
                      [("merchant_payable", "debit", total), ("payout_clearing", "credit", total)])
            paid = self.due("payout_clearing", rail, day)
            if paid < self.as_of:
                self.post("pc_" + poid[3:], "payout_confirmed", paid, poid, biz, rail,
                          [("payout_clearing", "debit", total), ("bank_cash", "credit", total)])

    def _refunds_and_disputes(self):
        rng = self.rng
        for pid, p in list(self.payments.items()):
            roll = rng.random()
            day = p["day"] + timedelta(days=rng.randint(1, 6))
            if day >= self.as_of or roll > 0.09:
                continue
            if roll < 0.07:
                rid, table, acct = self.new_id("re_"), self.refunds, "refund_clearing"
                amt = p["gross"] if rng.random() < 0.6 else max(1, p["gross"] // 2)
                kinds = ("refund_requested", "refund_completed")
            elif RAILS[p["rail"]][2]:      # only card rails have disputes
                rid, table, acct = self.new_id("dp_"), self.disputes, "dispute_clearing"
                amt, kinds = p["gross"], ("dispute_opened", "dispute_withdrawn")
            else:
                continue
            table[rid] = dict(payment=pid, amount=amt, day=day)
            self.post("a" + rid, kinds[0], day, rid, p["business"], p["rail"],
                      [("merchant_payable", "debit", amt), (acct, "credit", amt)])
            done = self.due(acct, p["rail"], day)
            if done >= self.as_of:
                continue
            if kinds[1] == "refund_completed" and rng.random() < 0.08:   # refund bounced
                self.post("b" + rid, "refund_failed", done, rid, p["business"], p["rail"],
                          [(acct, "debit", amt), ("merchant_payable", "credit", amt)])
            else:
                self.post("b" + rid, kinds[1], done, rid, p["business"], p["rail"],
                          [(acct, "debit", amt), ("bank_cash", "credit", amt)])

    # ---- views over the ledger -------------------------------------------
    def balances(self):
        bal, first, n, rail = defaultdict(int), {}, defaultdict(int), {}
        for ev in self.events:
            for acct, sign, amt in ev["legs"]:
                if acct.endswith("_clearing"):
                    k = (acct, ev["business"], ev["ref"])
                    bal[k] += amt if sign == "debit" else -amt
                    first[k] = min(first.get(k, ev["day"]), ev["day"])
                    n[k] += 1
                    rail[k] = ev["rail"]
        return {k: (v, first[k], n[k], rail[k]) for k, v in bal.items() if v}

    def answer_key(self):
        """Label every open item. Anything no fault touched must be a normal wait."""
        key = {}
        for k, (bal, first, n, rail) in self.balances().items():
            if k in self.truth:
                cause, inc = self.truth[k]
            else:
                acct = k[0]
                if n != 1 or self.due(acct, rail, first) < self.as_of:
                    raise AssertionError(f"open item with no planted cause: {k}")
                late_if_no_holiday = self.due(acct, rail, first, holidays=False) < self.as_of
                cause, inc = ("holiday_delay" if late_if_no_holiday else "in_flight"), None
            key["|".join(k)] = dict(cause=cause, incident=inc, balance=bal, currency=RAILS[rail][0])
        missing = [k for k in self.truth if "|".join(k) not in key]
        if missing:
            raise AssertionError(f"planted fault left no balance: {missing[:3]}")
        return key

    # ---- write to SQLite -------------------------------------------------
    def write(self, con):
        q = con.executemany
        q("INSERT INTO currencies VALUES (?,?)", DECIMALS.items())
        q("INSERT INTO rails VALUES (?,?,?,?,?)", [(r, *v[:4]) for r, v in RAILS.items()])
        q("INSERT INTO clearing_sla VALUES (?,?,?,?)",
          [(a, r, *v) for a, rs in SLA.items() for r, v in rs.items()])
        cal = []
        for c in HOLIDAYS:
            b = w = 0
            for i in range(110):
                day = D("2026-09-14") + timedelta(days=i)
                ib, iw = is_business(c, day), is_business(c, day, False)
                b, w = b + ib, w + iw
                cal.append((c, day.isoformat(), ib, b, iw, w, HOLIDAYS[c].get(day.isoformat())))
        q("INSERT INTO calendar VALUES (?,?,?,?,?,?,?)", cal)
        con.execute("INSERT INTO as_of VALUES (?)", (self.as_of.isoformat(),))
        q("INSERT INTO merchants VALUES (?,?,?)", MERCHANTS)
        q("INSERT INTO payments VALUES (?,?,?,?,?,?,?)",
          [(k, p["business"], p["rail"], p["ccy"], p["gross"], p["fee"], p["day"].isoformat())
           for k, p in self.payments.items()])
        for name, table in (("refunds", self.refunds), ("disputes", self.disputes)):
            q(f"INSERT INTO {name} VALUES (?,?,?,?)",
              [(k, v["payment"], v["amount"], v["day"].isoformat()) for k, v in table.items()])
        q("INSERT INTO payouts VALUES (?,?,?,?,?,?)",
          [(k, v["business"], v["rail"], RAILS[v["rail"]][0], v["amount"], v["day"].isoformat())
           for k, v in self.payouts.items()])
        q("INSERT INTO payout_items VALUES (?,?,?)",
          [(k, pid, n) for k, items in self.payout_items.items() for pid, n in items.items()])
        q("INSERT INTO partner_files VALUES (?,?,?)",
          [(k, r, d.isoformat()) for k, (r, d) in self.files.items()])
        q("INSERT INTO partner_lines VALUES (?,?,?,?,?,?,?)",
          [(k, l["file"], l["ref"], l["gross"], l["fee"], l["net"], l["memo"]) for k, l in self.lines.items()])
        q("INSERT INTO partner_notices VALUES (?,?,?,?)",
          [(f"nt_{i:02d}", d.isoformat(), s, b) for i, (d, s, b) in enumerate(sorted(self.notices), 1)])
        q("INSERT INTO producer_events VALUES (?,?,?,?,?,?)",
          [(k, v[0], v[1].isoformat(), *v[2:]) for k, v in self.producers.items()])
        for e in self.events:
            con.execute("INSERT INTO ledger_events VALUES (?,?,?,?)",
                        (e["event_id"], e["producer_id"], e["kind"], e["day"].isoformat()))
            q("INSERT INTO ledger_entries (event_id,account,is_clearing,business,rail,currency,reference,"
              "direction,amount_minor) VALUES (?,?,?,?,?,?,?,?,?)",
              [(e["event_id"], a, a.endswith("_clearing"), e["business"], e["rail"], e["ccy"], e["ref"], s, m)
               for a, s, m in e["legs"]])
        con.commit()
