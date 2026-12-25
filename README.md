# Where is the money stuck?

SQL controls that find stuck payment money and say why, on a synthetic ledger covering Singapore, Malaysia and Japan. Claude is set up to investigate only what the SQL cannot explain.

![Open balances by cause in one test ledger](docs/stuck_money.svg)

Money moving through a payments company passes through **clearing accounts**, which should return to zero. When one doesn't, someone has to work out whether the money is late, lost or just waiting for a public holiday to end. The idea of checking clearing, timeliness and completeness comes from [Stripe's public article on its Ledger](https://stripe.dev/blog/ledger-stripe-system-for-tracking-and-validating-money-movement).

**Start here:** the [one-page incident memo](docs/incident_memo.md). A balance of MYR -441.40 hides two problems worth MYR 4,715.30 and MYR 2,753.90.

## Results so far

20 test ledgers, 4,088 open items. The SQL rules were committed before these ledgers were scored.

| | SQL only | SQL + Claude |
|---|---|---|
| Incidents fully explained | 151 of 219 (68.9%) | not run yet |
| Stuck money explained | 88.5% | not run yet |
| Confident but wrong | 0 items | not run yet |
| False alarms on healthy items | 0 of 3,092 | not run yet |

**The holiday calendar matters most.** Counting weekdays but ignoring public holidays would have marked 628 healthy items as late. With the calendar, none were.

**Read the SQL score with care.** The same project wrote the faults and the rules, so SQL gets every fault it has a rule for and none of the others. The score mostly shows how many planted faults had a rule. It is not evidence of real-world accuracy. Two better tests are built in and still to be run: the Claude comparison, and [faults planted by someone else](friend/README.md).

## How it works

1. **Ledger.** Double entry, whole numbers in minor units. Every event must balance in each currency or the run stops.
2. **SQL controls** ([sql/checks.sql](sql/checks.sql)):

| Control | Question |
|---|---|
| Clearing | Which balances are not zero, and does another item offset them? |
| Timeliness | Is it late, using that country's working days? |
| Completeness | Is a partner file or ledger event missing or duplicated? |
| Payouts | Does each payout equal the payments inside it? |
| Amounts | Is JPY out by 100x? Did the partner charge more than the contract? |

3. **Investigation** ([stuckmoney/investigate.py](stuckmoney/investigate.py)). Claude gets only the unexplained items.
   - It can read the database but not change it.
   - Offsetting items must add up to exactly zero. Other causes must be recalculated from source records.
   - A claim that fails becomes "I don't know". This checks the arithmetic, not whether the cause is right; the answer key does that.
   - It never posts a correction. A person decides.

Three fault types have no SQL rule on purpose: combined settlements, refunds netted off, and part payments. Each could become a rule once someone has seen it. The question is what happens the first time a new one appears.

## Run it

Python 3.12, nothing to install:

```
python run.py demo          # one ledger and what is stuck in it
python run.py test-sql      # the SQL results above
python -m unittest discover -s tests
```

The Claude run needs the `anthropic` package and an API key: use [the Colab notebook](notebooks/claude_run.ipynb). It uses `claude-opus-5-6`, stops at a set budget, and records the actual cost. If a safety filter declines a request, the API may retry it on another Claude model; the results list every model used.

## Limits

- All data is synthetic. [What is real and what is assumed](docs/ASSUMPTIONS.md).
- There is no bank statement in the model, so it can't confirm that cash arrived.
- No foreign exchange, reserves or partial payouts.
- The list of causes Claude chooses from includes the planted ones, which makes its task easier than real life.

Built with Claude Code, which wrote most of the code.
