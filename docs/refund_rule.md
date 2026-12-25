# The netted-refund rule

**What it finds.** The partner should pay a settlement in full and take a refund separately. If it pays the settlement minus the refund, two items stay open: the settlement looks short by the refund amount, and the refund never seems to complete. They add up to zero, so nothing is missing.

**How it decides.** [sql/checks_v3.sql](../sql/checks_v3.sql) pairs an unexplained partner item with an unexplained refund item when business, rail and currency match, the balances cancel exactly, and the partner did pay something. It doesn't use the partner's note.

**When it stays silent.** If two refunds fit one payment, or two payments fit one refund, it leaves them all unexplained. Guessing could close the wrong refund.

**Why the pairs are saved first.** The rule updates the same table it reads. Saving the pairs before the update means one item's change can't affect how its partner is found.

**Where it would fail on real data**
- Two refunds taken out of one payment: the amounts no longer match one to one, so it misses them.
- A partner that nets a refund and also changes its fee: the amounts differ, so it misses them.
- Two unrelated items with opposite amounts, for the same merchant and rail: it would pair them wrongly. Common price points make this more likely. Checking that the refund was requested before the settlement date would reduce the risk.
- A high-volume merchant with many equal refunds: most would be ambiguous and go to a person.
