-- The controls. Read top to bottom: integrity, then open balances, then one
-- view per known cause, then a single classification.
-- Sign convention: balance = debits - credits.
-- The three large summaries (open_items, open_items_due, producer_vs_ledger) are tables, not
-- views: several checks read them, and a view would regroup the whole ledger each time.

------------------------------------------------------------------ integrity
-- Every event must balance, in each currency. Any row here is a broken posting.
CREATE VIEW check_unbalanced_events AS
SELECT event_id, currency,
       SUM(CASE direction WHEN 'debit' THEN amount_minor ELSE -amount_minor END) AS difference
FROM ledger_entries
GROUP BY event_id, currency
HAVING difference <> 0;

-- PayNow and FPX have no dispute process, so a dispute there is a data error.
CREATE VIEW check_impossible_disputes AS
SELECT d.dispute_id, p.rail
FROM disputes d JOIN payments p USING (payment_id) JOIN rails r USING (rail)
WHERE r.supports_disputes = 0;

-------------------------------------------------------------- open balances
-- CLEARING: a clearing account should return to zero for each business and
-- reference. Whatever is left over is money we cannot yet account for.
CREATE TABLE open_items AS
SELECT account || '|' || business || '|' || reference AS item_id,
       account, business, reference, rail, currency,
       SUM(CASE direction WHEN 'debit' THEN amount_minor ELSE -amount_minor END) AS balance_minor,
       COUNT(*) AS n_entries,
       MIN(event_date) AS opened_on
FROM ledger_entries JOIN ledger_events USING (event_id)
WHERE is_clearing = 1
GROUP BY account, business, reference, rail, currency
HAVING balance_minor <> 0;
CREATE INDEX ix_open_ref ON open_items (account, reference);

-- TIMELINESS: when should each item have cleared?
-- A business-day clock that starts on a closed day starts on the next open day,
-- which is why a closed start day adds one to the index we look for.
-- due_ignoring_holidays is what a calendar without public holidays would say.
CREATE TABLE open_items_due AS
SELECT o.*,
       CASE s.day_type
         WHEN 'calendar' THEN date(o.opened_on, '+' || s.days || ' day')
         ELSE (SELECT MIN(c.day) FROM calendar c
               WHERE c.country = r.country AND c.is_business = 1
                 AND c.biz_idx >= k.biz_idx + (1 - k.is_business) + s.days)
       END AS due_on,
       CASE s.day_type
         WHEN 'calendar' THEN date(o.opened_on, '+' || s.days || ' day')
         ELSE (SELECT MIN(c.day) FROM calendar c
               WHERE c.country = r.country AND c.is_weekday = 1
                 AND c.weekday_idx >= k.weekday_idx + (1 - k.is_weekday) + s.days)
       END AS due_ignoring_holidays
FROM open_items o
JOIN rails r USING (rail)
JOIN clearing_sla s ON s.account = o.account AND s.rail = o.rail
JOIN calendar k ON k.country = r.country AND k.day = o.opened_on;

------------------------------------------------------- one view per known cause
-- Normal waiting: only the opening entry exists and it is not late yet.
CREATE VIEW check_waiting AS
SELECT item_id,
       CASE WHEN due_ignoring_holidays < a.day THEN 'holiday_delay' ELSE 'in_flight' END AS cause,
       'due ' || due_on AS detail
FROM open_items_due, as_of a
WHERE n_entries = 1 AND business <> 'UNMAPPED' AND due_on >= a.day
  AND ((account = 'partner_clearing' AND balance_minor > 0)
    OR (account <> 'partner_clearing' AND balance_minor < 0));

-- COMPLETENESS (files): the settlement file for the due date never arrived.
CREATE VIEW check_missing_file AS
SELECT i.item_id, 'missing_partner_file' AS cause,
       'no ' || i.rail || ' file for ' || i.due_on AS detail
FROM open_items_due i JOIN as_of a
LEFT JOIN partner_files f ON f.rail = i.rail AND f.file_date = i.due_on
WHERE i.account = 'partner_clearing' AND i.n_entries = 1 AND i.balance_minor > 0
  AND i.due_on < a.day AND f.file_id IS NULL;

-- COMPLETENESS (events): compare every upstream event with the ledger.
-- posted = 0 is a missing event, posted > 1 is a duplicate.
CREATE TABLE producer_vs_ledger AS
SELECT p.producer_id, p.event_type, p.reference, p.clearing_account, p.clearing_delta_minor,
       COUNT(DISTINCT e.event_id) AS posted,
       COALESCE(SUM(CASE l.direction WHEN 'debit' THEN l.amount_minor
                                     WHEN 'credit' THEN -l.amount_minor END), 0) AS ledger_delta_minor
FROM producer_events p
LEFT JOIN ledger_events e USING (producer_id)
LEFT JOIN ledger_entries l ON l.event_id = e.event_id AND l.account = p.clearing_account
GROUP BY p.producer_id;
CREATE INDEX ix_pvl_ref ON producer_vs_ledger (reference, clearing_account);

CREATE VIEW check_missing_event AS
SELECT i.item_id, 'missing_ledger_event' AS cause,
       p.event_type || ' ' || p.producer_id || ' was never posted' AS detail
FROM open_items i
JOIN producer_vs_ledger p ON p.reference = i.reference AND p.clearing_account = i.account
WHERE p.posted = 0 AND i.balance_minor + p.clearing_delta_minor = 0;

CREATE VIEW check_duplicate AS
SELECT i.item_id, 'duplicate_posting' AS cause,
       p.producer_id || ' posted ' || p.posted || ' times' AS detail
FROM open_items i
JOIN producer_vs_ledger p ON p.reference = i.reference AND p.clearing_account = i.account
WHERE p.posted > 1 AND i.balance_minor = p.ledger_delta_minor - p.clearing_delta_minor;

-- SCALE: a zero-decimal currency was multiplied or divided by 100.
-- The lower bound allows for rounding when each leg was divided separately.
CREATE VIEW check_scale AS
SELECT i.item_id, 'currency_scale' AS cause,
       'upstream ' || ABS(p.clearing_delta_minor) || ', ledger ' || ABS(p.ledger_delta_minor) AS detail
FROM open_items i
JOIN currencies c ON c.currency = i.currency AND c.decimals = 0
JOIN producer_vs_ledger p ON p.reference = i.reference AND p.clearing_account = i.account
WHERE p.posted = 1
  AND i.balance_minor = p.ledger_delta_minor - p.clearing_delta_minor
  AND (p.ledger_delta_minor = p.clearing_delta_minor * 100
    OR ABS(p.ledger_delta_minor * 100 - p.clearing_delta_minor) < 200);

-- SPLIT: the same reference is open for two businesses with opposite balances.
CREATE VIEW check_wrong_business AS
SELECT a.item_id, 'wrong_business' AS cause, 'offsets ' || b.item_id AS detail
FROM open_items a
JOIN open_items b ON b.account = a.account AND b.reference = a.reference
                 AND b.currency = a.currency AND b.business <> a.business
                 AND b.balance_minor = -a.balance_minor;

-- FEES: the partner charged more than the contract, and the gap is the fee gap.
CREATE VIEW check_fee AS
SELECT i.item_id, 'fee_change' AS cause,
       'partner fee ' || n.fee_minor || ', contract '
         || ((n.gross_minor * r.partner_fee_bps + 5000) / 10000) AS detail
FROM open_items i
JOIN rails r USING (rail)
JOIN partner_lines n ON n.reference = i.reference
WHERE i.account = 'partner_clearing' AND i.n_entries = 2
  AND i.balance_minor = n.fee_minor - (n.gross_minor * r.partner_fee_bps + 5000) / 10000;

-- PAYOUTS: a payout must equal the sum of the payments inside it.
CREATE VIEW check_payout_total AS
SELECT i.item_id, 'payout_total_wrong' AS cause,
       'initiated ' || p.amount_minor || ', items add to ' || SUM(t.net_minor) AS detail
FROM open_items i
JOIN payouts p ON p.payout_id = i.reference
JOIN payout_items t USING (payout_id)
WHERE i.account = 'payout_clearing'
GROUP BY i.item_id, p.amount_minor, i.balance_minor
HAVING SUM(t.net_minor) - p.amount_minor = i.balance_minor;

-- REFERENCES: a credit nobody owns matches exactly one late payment on the same
-- rail, amount and settlement date. If two could match, we do not guess.
CREATE VIEW check_wrong_reference AS
WITH pairs AS (
  SELECT p.item_id AS payment_item, u.item_id AS orphan_item,
         COUNT(*) OVER (PARTITION BY p.item_id) AS orphans_for_payment,
         COUNT(*) OVER (PARTITION BY u.item_id) AS payments_for_orphan
  FROM open_items_due p
  JOIN open_items u ON u.business = 'UNMAPPED' AND u.rail = p.rail AND u.currency = p.currency
                   AND u.balance_minor = -p.balance_minor AND u.opened_on = p.due_on
  WHERE p.account = 'partner_clearing' AND p.n_entries = 1 AND p.business <> 'UNMAPPED'
)
SELECT payment_item AS item_id, 'wrong_reference' AS cause, 'offsets ' || orphan_item AS detail
FROM pairs WHERE orphans_for_payment = 1 AND payments_for_orphan = 1
UNION ALL
SELECT orphan_item, 'wrong_reference', 'offsets ' || payment_item
FROM pairs WHERE orphans_for_payment = 1 AND payments_for_orphan = 1;

-------------------------------------------------------------- classification
-- One answer per open item. Lower priority number wins. Items with no answer
-- are 'unexplained' and are the only ones passed on for investigation.
CREATE TABLE classified AS
WITH hits AS (
  SELECT 1 AS priority, item_id, cause, detail FROM check_waiting
  UNION ALL SELECT 2, * FROM check_missing_file
  UNION ALL SELECT 3, * FROM check_missing_event
  UNION ALL SELECT 4, * FROM check_duplicate
  UNION ALL SELECT 5, * FROM check_scale
  UNION ALL SELECT 6, * FROM check_wrong_business
  UNION ALL SELECT 7, * FROM check_payout_total
  UNION ALL SELECT 8, * FROM check_fee
  UNION ALL SELECT 9, * FROM check_wrong_reference
),
best AS (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY item_id ORDER BY priority, detail) AS rn FROM hits
)
SELECT i.item_id, i.account, i.business, i.reference, i.rail, i.currency,
       i.balance_minor, i.n_entries, i.opened_on, i.due_on,
       CAST(julianday(a.day) - julianday(i.due_on) AS INTEGER) AS days_late,
       COALESCE(b.cause, 'unexplained') AS cause, b.detail
FROM open_items_due i JOIN as_of a
LEFT JOIN best b ON b.item_id = i.item_id AND b.rn = 1;
