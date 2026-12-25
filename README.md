# Where is the money stuck?

SQL controls that find stuck payment money and say why, on a synthetic ledger covering Singapore, Malaysia and Japan. Claude investigates only what the SQL cannot explain.

![Open balances by cause in one test ledger](docs/stuck_money.svg)

Money moving through a payments company passes through **clearing accounts**, which should return to zero. When one doesn't, someone has to work out whether the money is late, lost or just waiting for a public holiday to end. The idea of checking clearing, timeliness and completeness comes from [Stripe's public article on its Ledger](https://stripe.dev/blog/ledger-stripe-system-for-tracking-and-validating-money-movement).

**Start here:** the [one-page incident memo](docs/incident_memo.md). A balance of MYR -441.40 hides two problems worth MYR 4,715.30 and MYR 2,753.90.

## Results: SQL alone

20 test ledgers, 4,088 open items. The SQL rules were committed before these ledgers were scored.

| | SQL only |
|---|---|
| Incidents fully explained | 151 of 219 (68.9%) |
| Stuck money explained | 88.5% |
| Confident but wrong | 0 items |
| False alarms on healthy items | 0 of 3,092 |

**The holiday calendar matters most.** Counting weekdays but ignoring public holidays would have marked 628 healthy items as late. With the calendar, none were.

**Read the SQL score with care.** The same project wrote the faults and the rules, so SQL gets every fault it has a rule for and none of the others. The score mostly shows how many planted faults had a rule. It is not evidence of real-world accuracy.

## Results: adding Claude

Claude (`claude-opus-5-6`) was given only the items SQL could not explain. It ran in two rounds, on different ledgers.

| | Round 1: partner's notes visible | Round 2: notes removed |
|---|---|---|
| Ledgers | 5 | 15 |
| Unexplained items Claude got right | 50 of 50 | 106 of 120 |
| Confident but wrong | 0 | **14** |
| Incidents explained, SQL only | 34 of 53 | 133 of 166 |
| Incidents explained, SQL + Claude | 53 of 53 | 152 of 166 |

**Why two rounds.** Round 1 was too easy: notes such as "PART 1 OF 2" gave answers away. I removed the notes for the other 15 ledgers after seeing round 1, and set the new answer key before round 2 ran. They are different tests, so the scores should not be added together.

**What went wrong in round 2.** All 14 misses are the same mistake. The partner paid 40%, 50% or 60% of a payment and nothing in the records said why. The answer key wanted "I don't know". Claude answered "part payment" 14 times out of 16, often noting that the records gave no reason. A part payment is what had been planted, so the guess was right, but it was stated as a finding. The arithmetic check could not catch this, because the amounts did add up.

**What I would change.** Report "how much is missing" and "why" separately, and require a source record for the why.

**What worked.** Without notes, Claude still matched every combined settlement and netted refund (90 of 90 items) from amounts, dates and businesses.

**How it was run.** Through Claude Code, with one fresh agent per ledger, not through the API, so there is no cost figure. Each agent was told to use only its own case folder, which held no answers. The logs of all 20 were checked and none opened the project code or answer keys. That is weaker than a locked-down environment. Each ledger was run once.

Still to do: [faults planted by someone else](friend/README.md).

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

Three explainable fault types have no SQL rule on purpose: combined settlements, refunds netted off, and part payments. Each could become a rule once someone has seen it. The question is what happens the first time a new one appears.

## Run it

Python 3.12, nothing to install:

```
python run.py demo          # one ledger and what is stuck in it
python run.py test-sql      # the SQL results above
python run.py compare-code  # re-score the saved Claude runs
python -m unittest discover -s tests
```

To repeat the Claude test in Claude Code, use `python run.py export-cases FOLDER`. There is also an API version, which has only been tested with a stand-in for the API: [the Colab notebook](notebooks/claude_run.ipynb) needs an API key, uses `claude-opus-5-6`, stops at a set budget, and records the actual cost. If a safety filter declines a request, the API may retry it on another Claude model; the results list every model used.

## Limits

- All data is synthetic. [What is real and what is assumed](docs/ASSUMPTIONS.md).
- There is no bank statement in the model, so it can't confirm that cash arrived.
- No foreign exchange, reserves or partial payouts.
- The list of causes Claude chooses from includes the planted ones, which makes its task easier than real life.

Built with Claude Code, which wrote most of the code.
