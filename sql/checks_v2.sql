-- Version 2: one rule added after the version 1 results were published.
-- checks.sql stays as it was, so those results can still be reproduced.

-- PART PAYMENTS: the partner says it paid only part, and what is still open is
-- exactly the payment minus everything settled so far. Both are required. A
-- short payment with no note stays unexplained: the size of a gap is not a reason.
CREATE VIEW check_partial_settlement AS
WITH settled AS (
  SELECT reference, SUM(gross_minor) AS settled_minor,
         MAX(memo LIKE 'PART %') AS partner_says_part
  FROM partner_lines
  GROUP BY reference
)
SELECT i.item_id, 'partial_settlement' AS cause,
       'partner paid ' || s.settled_minor || ' of ' || p.gross_minor AS detail
FROM open_items_due i JOIN as_of a
JOIN payments p ON p.payment_id = i.reference
JOIN settled s ON s.reference = i.reference
WHERE i.account = 'partner_clearing' AND i.due_on < a.day
  AND s.partner_says_part = 1
  AND s.settled_minor BETWEEN 1 AND p.gross_minor - 1
  AND i.balance_minor = p.gross_minor - s.settled_minor;

-- It may only answer items that version 1 left unexplained.
UPDATE classified
SET cause = 'partial_settlement',
    detail = (SELECT v.detail FROM check_partial_settlement v WHERE v.item_id = classified.item_id)
WHERE cause = 'unexplained' AND item_id IN (SELECT item_id FROM check_partial_settlement);
