-- Version 3: refunds netted out of a settlement. Runs after checks_v2.sql.
-- checks.sql and checks_v2.sql stay as they were, so their results can still be reproduced.

-- The partner should pay a settlement in full and take a refund separately. Sometimes
-- it pays the settlement minus the refund, in one line. That leaves two open items:
--   partner_clearing  +3000   the settlement looks 30.00 short
--   refund_clearing   -3000   the refund never seems to complete
-- They add up to zero, so nothing is missing. The partner's note is not needed.
--
-- This is a table, not a view, because the UPDATE below changes the rows it is built from.
CREATE TABLE netted_refund_pairs AS
WITH candidates AS (
  SELECT p.item_id AS payment_item, r.item_id AS refund_item,
         COUNT(*) OVER (PARTITION BY p.item_id) AS refunds_for_payment,
         COUNT(*) OVER (PARTITION BY r.item_id) AS payments_for_refund
  FROM classified p
  JOIN classified r ON r.business = p.business AND r.rail = p.rail AND r.currency = p.currency
                   AND r.balance_minor = -p.balance_minor
  WHERE p.account = 'partner_clearing' AND r.account = 'refund_clearing'
    AND p.cause = 'unexplained' AND r.cause = 'unexplained'
    AND p.balance_minor > 0
    AND p.n_entries > 1          -- the partner did pay something, just not all of it
)
-- If two refunds fit one payment, or two payments fit one refund, we do not guess.
SELECT payment_item, refund_item
FROM candidates
WHERE refunds_for_payment = 1 AND payments_for_refund = 1;

UPDATE classified
SET cause = 'refund_netted',
    detail = 'offsets ' || (SELECT CASE classified.item_id WHEN payment_item THEN refund_item ELSE payment_item END
                            FROM netted_refund_pairs
                            WHERE classified.item_id IN (payment_item, refund_item))
WHERE item_id IN (SELECT payment_item FROM netted_refund_pairs
                  UNION ALL SELECT refund_item FROM netted_refund_pairs);
