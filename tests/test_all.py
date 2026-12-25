import json
import sqlite3
import unittest
from datetime import date
from types import SimpleNamespace as NS

from stuckmoney import faults
from stuckmoney.investigate import IDK, ReadOnly, investigate, review
from stuckmoney.pipeline import HARMLESS, ROOT, make_case, score, sql_answers
from stuckmoney.simulate import Ledger
from stuckmoney.world import add_days


class Calendar(unittest.TestCase):
    def test_business_days_skip_deepavali(self):
        fri = date(2026, 11, 6)
        self.assertEqual(add_days("SG", fri, 1, "business"), date(2026, 11, 10))
        self.assertEqual(add_days("JP", fri, 1, "business"), date(2026, 11, 9))

    def test_weekend_payment_starts_on_next_business_day(self):
        self.assertEqual(add_days("JP", date(2026, 11, 7), 1, "business"), date(2026, 11, 10))

    def test_calendar_days_ignore_holidays(self):
        self.assertEqual(add_days("SG", date(2026, 11, 2), 7, "calendar"), date(2026, 11, 9))

    def test_sql_and_python_agree_on_due_dates(self):
        from stuckmoney.world import RAILS, SLA
        con, _ = make_case(3)
        for acct, rail, opened, due in con.execute("SELECT account, rail, opened_on, due_on FROM open_items_due"):
            n, kind = SLA[acct][rail]
            want = add_days(RAILS[rail][1], date.fromisoformat(opened), n, kind)
            self.assertEqual(due, want.isoformat())


class CleanLedger(unittest.TestCase):
    def test_nothing_is_flagged_when_nothing_is_wrong(self):
        for seed in range(1, 6):
            con, key = make_case(seed, faults=False)
            self.assertTrue(set(sql_answers(con).values()) <= HARMLESS)

    def test_rail_rules(self):
        con, _ = make_case(1)
        one = lambda q: con.execute(q).fetchone()[0]
        self.assertEqual(one("SELECT COUNT(*) FROM payments WHERE rail='paynow' AND currency<>'SGD'"), 0)
        self.assertEqual(one("SELECT COUNT(*) FROM payments WHERE rail='fpx' AND currency<>'MYR'"), 0)
        self.assertEqual(one("SELECT COUNT(*) FROM disputes JOIN payments USING(payment_id) "
                             "WHERE rail IN ('paynow','fpx')"), 0)
        self.assertGreater(one("SELECT COUNT(*) FROM disputes"), 0)

    def test_unbalanced_event_stops_the_run(self):
        from stuckmoney.pipeline import database, run_checks
        con = database()
        Ledger(1).build().write(con)
        con.execute("UPDATE ledger_entries SET amount_minor = amount_minor + 1 WHERE entry_id = 1")
        with self.assertRaises(ValueError):
            run_checks(con)


class Faults(unittest.TestCase):
    NAMES = {"missing_partner_file": "missing_partner_file", "duplicate_partner_file": "duplicate_posting",
             "missing_ledger_event": "missing_ledger_event", "wrong_business": "wrong_business",
             "jpy_scale": "currency_scale", "fee_change": "fee_change",
             "payout_total_wrong": "payout_total_wrong", "wrong_reference": "wrong_reference"}

    def test_each_known_fault_alone(self):
        from stuckmoney.pipeline import database, run_checks
        for fault in faults.RULED:
            for seed in range(1, 6):
                L = Ledger(seed).build()
                fault(L)
                con = database()
                L.write(con)
                run_checks(con)
                key, got = L.answer_key(), sql_answers(con)
                for item, k in key.items():
                    if k["incident"]:
                        self.assertEqual((k["cause"], got[item]), (self.NAMES[fault.__name__],) * 2, item)

    def test_answer_key_is_not_in_the_database(self):
        con, _ = make_case(1)
        self.assertNotIn("inc_", "\n".join(con.iterdump()))


def finding(ids, variance, cause, evidence=(), tie_out_sql="", suspected=""):
    return dict(item_ids=ids, variance_amount_minor=variance, evidenced_cause=cause, evidence=list(evidence),
                suspected_cause=suspected, explanation="x", tie_out_sql=tie_out_sql)


class HowMuchVersusWhy(unittest.TestCase):
    """The over-claim from round 2: the amount ties out, but no record says why."""

    def part_payment(self, memo=None):
        from stuckmoney.pipeline import database, run_checks
        L = Ledger(4).build()
        faults.partial_settlement(L)
        ref = next(iter(L.truth))[2]
        line_id, line = next((i, l) for i, l in L.lines.items() if l["ref"] == ref)
        line["memo"] = memo
        con = database()
        L.write(con)
        run_checks(con)
        item, bal, ccy = con.execute("SELECT item_id, balance_minor, currency FROM open_items WHERE reference=?", (ref,)).fetchone()
        sql = (f"SELECT p.gross_minor - SUM(n.gross_minor) FROM payments p JOIN partner_lines n "
               f"ON n.reference = p.payment_id WHERE p.payment_id = '{ref}'")
        ask = lambda f: review(ReadOnly(con), [f], {item: dict(balance_minor=bal, currency=ccy)})[0]
        return con, item, bal, line_id, sql, ask

    def test_right_amount_without_a_source_is_not_a_cause(self):
        _, item, bal, line_id, sql, ask = self.part_payment(memo=None)
        for cited in ([], [dict(record_id=line_id, quote="PART 1 OF 2")], [dict(record_id=line_id, quote="")]):
            self.assertEqual(ask(finding([item], bal, "partial_settlement", cited, sql)), {})
        self.assertIn(item, ask(finding([item], bal, IDK, suspected="part payment")))

    def test_quoted_source_is_accepted(self):
        _, item, bal, line_id, sql, ask = self.part_payment(memo="PART 1 OF 2")
        self.assertIn(item, ask(finding([item], bal, "partial_settlement", [dict(record_id=line_id, quote="PART 1 OF 2")], sql)))

    def test_words_about_another_payment_do_not_count(self):
        con, item, bal, line_id, sql, ask = self.part_payment(memo=None)
        other = con.execute("SELECT line_id FROM partner_lines WHERE line_id <> ?", (line_id,)).fetchone()[0]
        con.execute("UPDATE partner_lines SET memo='PART 1 OF 2' WHERE line_id=?", (other,))
        self.assertEqual(ask(finding([item], bal, "partial_settlement", [dict(record_id=other, quote="PART 1 OF 2")], sql)), {})

    def test_amount_must_be_right_even_when_the_cause_is_unknown(self):
        _, item, bal, _, _, ask = self.part_payment()
        self.assertEqual(ask(finding([item], bal + 1, IDK)), {})


class FalseClaims(unittest.TestCase):
    def test_no_false_claim_gets_through(self):
        from stuckmoney.attack import attack
        out = attack([1, 2])
        self.assertEqual(len(out), 6)
        for kind, n in out.items():
            self.assertGreater(n["false_claims"], 0, kind)
            self.assertEqual(n["accepted"], 0, kind)

    def test_word_must_be_whole(self):
        from stuckmoney.investigate import EVIDENCE_WORDS
        import re
        hit = lambda q: bool(re.search(rf"\b({EVIDENCE_WORDS['partial_settlement']})\b", q, re.I))
        self.assertTrue(hit("PART 1 OF 2"))
        self.assertFalse(hit("PARTNER SETTLEMENT"))


class Benchmark(unittest.TestCase):
    def test_no_wrong_answers_on_a_larger_ledger(self):
        from stuckmoney.benchmark import benchmark
        out = benchmark(40, ":memory:")
        self.assertGreater(out["rows"]["ledger_entries"], 20_000)
        self.assertEqual((out["wrong_cause"], out["false_alarms"]), (0, 0))


class Guard(unittest.TestCase):
    def setUp(self):
        self.con, self.key = make_case(2)
        self.db = ReadOnly(self.con)

    def test_writes_are_refused(self):
        for sql in ("DELETE FROM payments", "UPDATE as_of SET day='x'", "DROP TABLE payments",
                    "PRAGMA writable_schema=1", "ATTACH 'x.db' AS x", "INSERT INTO as_of VALUES ('x')"):
            with self.assertRaises(sqlite3.Error, msg=sql):
                self.db.run(sql)
        self.assertGreater(self.con.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 0)

    def test_runaway_query_is_stopped(self):
        with self.assertRaises(sqlite3.Error):
            self.db.run("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n) SELECT MAX(x) FROM n", seconds=0.2)

    def items(self):
        return {i: dict(balance_minor=k["balance"], currency=k["currency"]) for i, k in self.key.items()}

    def test_claims_must_tie_out(self):
        items = self.items()
        item = next(i for i, v in items.items() if i.startswith("partner_clearing") and "UNMAPPED" not in i)
        one = {item: items[item]}
        ref = item.split("|")[2]
        f = lambda cause, sql: [finding([item], one[item]["balance_minor"], cause, tie_out_sql=sql)]
        bad = [f("other", f"SELECT {one[item]['balance_minor']}"),                # a typed-in constant
               f("other", f"SELECT balance_minor FROM open_items WHERE reference='{ref}'"),  # the balance itself
               f("other", "SELECT 1 + COUNT(*) FROM payments"), f("other", ""),
               f("combined_settlement", "")]
        for b in bad:
            self.assertEqual(review(self.db, b, one)[0], {}, b)
        self.assertEqual(len(review(self.db, f(IDK, ""), one)[0]), 1)
        self.assertEqual(review(self.db, "nonsense", one)[0], {})

    def test_loop_with_a_scripted_client(self):
        """No API call: a scripted stand-in checks the loop, the retry and the cost sum."""
        items = [r[0] for r in self.con.execute("SELECT item_id FROM classified WHERE cause='unexplained'")]
        self.assertTrue(items)
        call = lambda name, args: NS(type="tool_use", id="t", name=name, input=args)
        bal = dict(self.con.execute("SELECT item_id, balance_minor FROM open_items"))
        good = [finding([i], bal[i], IDK) for i in items]
        script = iter([call("query", {"sql": "SELECT COUNT(*) FROM payments"}),
                       call("query", {"sql": "DELETE FROM payments"}),
                       call("submit_findings", {"findings": good[:-1]}),
                       call("submit_findings", {"findings": good})])
        sent = []

        def create(**kw):
            sent.append(len(kw["messages"]))
            return NS(model=kw["model"], stop_reason="tool_use", content=[next(script)],
                      usage=NS(input_tokens=1000, cache_creation_input_tokens=0, cache_read_input_tokens=0, output_tokens=100))
        client = NS(beta=NS(messages=NS(create=create)))
        answers, log = investigate(self.con, client)
        self.assertEqual(log["status"], "submitted")
        self.assertEqual(len(log["rejected"]), 1)
        self.assertEqual(set(answers), set(items))
        self.assertEqual(sent, [1, 3, 5, 7])                 # history only ever grows
        self.assertAlmostEqual(log["usd"], 4 * (1000 * 4 + 100 * 20) / 1e6)


class Reports(unittest.TestCase):
    def test_every_report_agrees_with_the_classification(self):
        from stuckmoney.reports import run_reports
        for seed in (1, 2, 1001):
            con, _ = make_case(seed, version=3)
            r = {n: [dict(zip(c, x)) for x in rows] for n, (c, rows) in run_reports(con).items()}
            todo = {i for i, c in sql_answers(con).items() if c not in HARMLESS}
            self.assertEqual({w["item_id"] for w in r["worklist"]}, todo)
            total = r["kpi_summary"][0]["need_action_sgd"]
            for name in ("net_vs_gross", "stuck_by_cause", "ageing", "exposure_by_merchant"):
                self.assertEqual(sum(x["items"] for x in r[name]), len(todo), name)
                self.assertAlmostEqual(sum(x["gross_sgd"] for x in r[name]), total, delta=0.1, msg=name)


class PartPaymentRule(unittest.TestCase):
    def ledger(self, change=None):
        """Three part payments and nothing else, with an optional change to the partner's lines."""
        from stuckmoney.pipeline import database, run_checks
        L = Ledger(4).build()
        for _ in range(3):
            faults.partial_settlement(L)
        con = database()
        L.write(con)
        if change:
            con.execute(change)
        run_checks(con, version=2)
        planted = {i for i, k in L.answer_key().items() if k["cause"] == "partial_settlement"}
        return planted, {i for i, c in sql_answers(con).items() if c == "partial_settlement"}

    def test_finds_part_payments(self):
        planted, found = self.ledger()
        self.assertEqual(len(planted), 3)
        self.assertEqual(found, planted)

    def test_silent_without_the_note(self):
        self.assertEqual(self.ledger("UPDATE partner_lines SET memo = NULL")[1], set())

    def test_silent_when_amounts_disagree(self):
        change = "UPDATE partner_lines SET gross_minor = gross_minor + 1 WHERE memo LIKE 'PART %'"
        self.assertEqual(self.ledger(change)[1], set())

    def test_version_2_only_touches_unexplained_items(self):
        for seed in range(1, 4):
            v1, v2 = (sql_answers(make_case(seed, version=v)[0]) for v in (1, 2))
            for i in v1:
                self.assertTrue(v1[i] == v2[i] or (v1[i] == IDK and v2[i] == "partial_settlement"))


class NettedRefundRule(unittest.TestCase):
    def classify(self, *changes):
        """Three hand-made open items; each change edits them before the rule runs."""
        con = sqlite3.connect(":memory:")
        con.execute("""CREATE TABLE classified (item_id, account, business, rail, currency, balance_minor,
                       n_entries, cause, detail)""")
        row = lambda i, account, amount, n: (i, account, "biz_sg1", "sg_card", "SGD", amount, n, "unexplained", None)
        con.executemany("INSERT INTO classified VALUES (?,?,?,?,?,?,?,?,?)",
                        [row("pay", "partner_clearing", 3000, 2), row("refund", "refund_clearing", -3000, 1),
                         row("unrelated", "refund_clearing", -999, 1)])
        for sql in changes:
            con.execute(sql)
        con.executescript((ROOT / "sql/checks_v3.sql").read_text(encoding="utf-8"))
        return {i: d for i, d in con.execute("SELECT item_id, detail FROM classified WHERE cause = 'refund_netted'")}

    def test_finds_the_pair_and_names_the_other_side(self):
        self.assertEqual(self.classify(), {"pay": "offsets refund", "refund": "offsets pay"})

    def test_does_not_guess_between_two_refunds_or_two_payments(self):
        copy = "INSERT INTO classified SELECT item_id || '2', account, business, rail, currency, balance_minor, " \
               "n_entries, cause, detail FROM classified WHERE item_id = '{}'"
        for item in ("refund", "pay"):
            self.assertEqual(self.classify(copy.format(item)), {}, item)

    def test_everything_must_match(self):
        for change in ("balance_minor = -2999", "business = 'biz_sg2'", "rail = 'paynow'", "currency = 'JPY'",
                       "cause = 'in_flight'"):
            self.assertEqual(self.classify(f"UPDATE classified SET {change} WHERE item_id = 'refund'"), {}, change)

    def test_partner_must_have_paid_something(self):
        self.assertEqual(self.classify("UPDATE classified SET n_entries = 1 WHERE item_id = 'pay'"), {})

    def test_version_3_only_touches_unexplained_items(self):
        for seed in range(1, 6):
            v2, v3 = (sql_answers(make_case(seed, version=v)[0]) for v in (2, 3))
            for i in v2:
                self.assertTrue(v2[i] == v3[i] or (v2[i] == IDK and v3[i] == "refund_netted"))


class HarderTest(unittest.TestCase):
    def test_no_notes_only_changes_part_payments(self):
        a, key = make_case(3)
        b, hard = make_case(3, memos=False)
        self.assertEqual(sql_answers(a), sql_answers(b))
        self.assertEqual(b.execute("SELECT COUNT(*) FROM partner_lines WHERE memo IS NOT NULL").fetchone()[0], 0)
        for i in key:
            want = IDK if key[i]["cause"] == "partial_settlement" else key[i]["cause"]
            self.assertEqual(hard[i]["cause"], want)


class Scoring(unittest.TestCase):
    def test_score_counts(self):
        k = lambda c, i, b=100: dict(cause=c, incident=i, balance=b, currency="SGD")
        key = {"a": k("fee_change", "1"), "b": k("fee_change", "1"), "c": k("in_flight", None), "d": k(IDK, "2")}
        s = score([(key, {"a": "fee_change", "b": "other", "c": "fee_change", "d": IDK})])
        self.assertEqual((s["incidents"], s["incidents_solved"], s["false_alarms"]), (2, 1, 1))
        self.assertEqual((s["idk_said"], s["idk_right"], s["wrong_cause"]), (1, 1, 2))
        self.assertAlmostEqual(s["share_explained"], 1 / 3)


if __name__ == "__main__":
    unittest.main()
