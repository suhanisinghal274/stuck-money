-- Finance reports for one ledger. Each query starts with "-- name: <file>" and is
-- exported to outputs/<file>.csv, ready for Tableau or Excel.
-- fx_sgd holds fixed illustrative rates; to_sgd turns minor units into SGD.

-- name: kpi_summary
-- The headline: how much is open, how much is really late, how much has no cause yet.
SELECT COUNT(*) AS open_items,
       SUM(cause IN ('in_flight','holiday_delay')) AS waiting_normally,
       SUM(cause NOT IN ('in_flight','holiday_delay')) AS need_action,
       SUM(cause = 'unexplained') AS no_cause_found,
       ROUND(SUM(ABS(balance_minor) * to_sgd), 2) AS gross_open_sgd,
       ROUND(SUM(CASE WHEN cause NOT IN ('in_flight','holiday_delay') THEN ABS(balance_minor) * to_sgd ELSE 0 END), 2) AS need_action_sgd
FROM classified JOIN fx_sgd USING (currency);

-- name: net_vs_gross
-- A small net balance can hide large opposite errors. Compare it with the gross.
SELECT account, rail, currency, COUNT(*) AS items,
       SUM(balance_minor) AS net_minor, SUM(ABS(balance_minor)) AS gross_minor,
       ROUND(ABS(SUM(balance_minor)) * to_sgd, 2) AS net_sgd,
       ROUND(SUM(ABS(balance_minor)) * to_sgd, 2) AS gross_sgd
FROM classified JOIN fx_sgd USING (currency)
WHERE cause NOT IN ('in_flight','holiday_delay')
GROUP BY account, rail, currency
ORDER BY gross_sgd DESC;

-- name: stuck_by_cause
SELECT cause, currency, COUNT(*) AS items, SUM(ABS(balance_minor)) AS gross_minor,
       ROUND(SUM(ABS(balance_minor)) * to_sgd, 2) AS gross_sgd, MAX(days_late) AS oldest_days_late
FROM classified JOIN fx_sgd USING (currency)
WHERE cause NOT IN ('in_flight','holiday_delay')
GROUP BY cause, currency
ORDER BY gross_sgd DESC;

-- name: ageing
-- Items that need action, by days past the date they should have cleared.
SELECT CASE WHEN days_late <= 0 THEN '1. Not due yet'
            WHEN days_late <= 7 THEN '2. 1-7 days'
            WHEN days_late <= 14 THEN '3. 8-14 days'
            ELSE '4. 15+ days' END AS bucket,
       COUNT(*) AS items, ROUND(SUM(ABS(balance_minor) * to_sgd), 2) AS gross_sgd
FROM classified JOIN fx_sgd USING (currency)
WHERE cause NOT IN ('in_flight','holiday_delay')
GROUP BY bucket ORDER BY bucket;

-- name: exposure_by_merchant
SELECT c.business, COALESCE(m.name, 'No owner yet') AS merchant, COUNT(*) AS items,
       ROUND(SUM(ABS(balance_minor) * to_sgd), 2) AS gross_sgd
FROM classified c JOIN fx_sgd USING (currency) LEFT JOIN merchants m USING (business)
WHERE cause NOT IN ('in_flight','holiday_delay')
GROUP BY c.business ORDER BY gross_sgd DESC;

-- name: worklist
-- The audit trail: every item that needs action, which rule decided, why, and who is next.
SELECT item_id, currency, balance_minor, due_on, days_late, cause,
       COALESCE(detail, 'no rule matched') AS evidence,
       CASE WHEN cause = 'unexplained' THEN 'none'
            WHEN cause = 'partial_settlement' THEN 'sql/checks_v2.sql'
            WHEN cause = 'refund_netted' THEN 'sql/checks_v3.sql'
            ELSE 'sql/checks.sql' END AS decided_by,
       a.day AS decided_as_of,
       CASE WHEN cause = 'unexplained' THEN 'needs investigation'
            ELSE 'cause found, fix needs approval' END AS status
FROM classified JOIN as_of a JOIN fx_sgd USING (currency)
WHERE cause NOT IN ('in_flight','holiday_delay')
ORDER BY ABS(balance_minor) * to_sgd DESC, item_id;
