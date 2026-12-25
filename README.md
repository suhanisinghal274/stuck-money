# Where is the money stuck?

[![Tests](https://github.com/suhanisinghal274/stuck-money/actions/workflows/ci.yml/badge.svg)](https://github.com/suhanisinghal274/stuck-money/actions/workflows/ci.yml)

**SQL controls that find stuck payment money and say why, on a synthetic ledger. Claude investigates only what the SQL cannot explain, and must cite a source record before naming a cause.**

It covers three separate single-currency markets: Singapore (SGD), Malaysia (MYR) and Japan (JPY). It does not model cross-border settlement or foreign exchange.

| Question | Result |
|---|---|
| How much can fixed SQL rules explain? | Named the correct cause for 131 of 219 planted incidents, and correctly left 20 with no evidence unexplained. 0 false alarms on 3,092 healthy items |
| Where did Claude fail? | 14 times it stated a likely cause as fact when the records gave no reason |
| Was that fixed? | Yes in testing. On 10 ledgers it had never seen, it made 0 such mistakes and got 75 of 75 items right |
| Can the evidence check be fooled? | It let 236 of 4,600 deliberately false claims through. After a fix, 0 |
| Does the SQL hold up at size? | 986,011 ledger entries: 86 s before one fix, 17 to 19 s after, same answers |

![Clearing account dashboard for one test ledger](docs/dashboard.svg)

**Start here:** the [one-page incident memo](docs/incident_memo.md). A balance of MYR -441.40 hides two problems worth MYR 4,715.30 and MYR 2,753.90.

## The business problem

Money moving through a payments company passes through **clearing accounts**, which should return to zero. When one doesn't, someone has to work out why:

- the partner's settlement file never arrived, or was loaded twice;
- the partner paid several payments as one lump sum, or took a refund out of a settlement;
- a Japanese yen amount was treated as if it had cents;
- nothing is wrong, and the money is waiting for a public holiday to end.

A missed problem leaves a merchant unpaid or the books wrong. A false alarm wastes an analyst's day. A confident wrong answer is worse, because someone may post a correction from it. So the design goal is **never state a cause the records don't support**.

The idea of checking clearing, timeliness and completeness comes from [Stripe's public article on its Ledger](https://stripe.dev/blog/ledger-stripe-system-for-tracking-and-validating-money-movement).

## How it works

```mermaid
flowchart LR
    A[Upstream events<br/>+ partner files] --> B[Double-entry ledger]
    B --> C{Every event<br/>balances?}
    C -- no --> X[Stop the run]
    C -- yes --> D[Open balances in<br/>clearing accounts]
    D --> E{Not due yet, on that<br/>country's calendar?}
    E -- yes --> F[Waiting normally]
    E -- no --> G{SQL rule<br/>matches?}
    G -- yes --> H[Cause + evidence]
    G -- no --> I[Claude investigates<br/>read-only]
    I --> J{Amount ties out and<br/>a record says why?}
    J -- yes --> H
    J -- no --> K[I don't know]
    H --> L[A person approves the fix]
    K --> L
```

1. **Ledger.** Double entry, whole numbers in minor units.
2. **SQL rules.** One view per known cause in [sql/checks.sql](sql/checks.sql), plus two later rules for [part payments](sql/checks_v2.sql) and [netted refunds](sql/checks_v3.sql).
3. **Investigation.** Claude gets only the unexplained items ([stuckmoney/investigate.py](stuckmoney/investigate.py)).

Three explainable fault types have no version 1 rule on purpose: combined settlements, refunds netted off, and part payments. Each can become a rule once someone has seen it, as part payments did in version 2 and netted refunds in version 3. The question is what happens the first time a new one appears.

## Controls and audit trail

| Risk | Control |
|---|---|
| A broken posting hides in the totals | Every event must balance in each currency, or the run stops |
| Large errors cancel out | Balances are checked item by item, and reported gross as well as net |
| Healthy items flagged as late | Due dates use each country's public holidays |
| A file or event is missing or duplicated | Every upstream event is compared with the ledger |
| A payout doesn't match its payments | Payout total is recalculated from its items |
| Two payments could match one credit | The rule refuses to guess |
| Claude changes the data | Database access is read-only |
| Claude makes up a number | Offsetting items must add to exactly zero; other amounts are recalculated from source records |
| Claude gives a plausible but unproven cause | The cause needs a quote from a partner record about that payment, checked by code. A guess goes in a separate field. **Limit:** code matches words, it does not understand them |

Nothing here posts a correction. A person decides.

**Audit trail.** [outputs/worklist.csv](outputs/worklist.csv) lists every item needing action after the SQL step, largest first, with its cause, the evidence, which rule file decided, the date and the approval status.

## Results: SQL alone

20 test ledgers, 4,088 open items. The SQL rules were committed before these ledgers were scored.

| | SQL only |
|---|---|
| Correct cause named | 131 of 219 (59.8%) |
| No evidence of a cause, correctly left unexplained | 20 of 219 |
| Fault types with no rule, not explained | 68 of 219 |
| Stuck money explained | 88.5% |
| Confident but wrong | 0 items |
| False alarms on healthy items | 0 of 3,092 |

**How incidents are counted.** `run.py` and the saved results add the first two rows together and report 151 of 219 (68.9%) as "fully explained". The incident counts in the later tables are added up the same way.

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

**Why two rounds.** Round 1 was too easy: notes such as "PART 1 OF 2" gave answers away. The notes were removed from the other 15 ledgers after seeing round 1, and the new answer key was set before round 2 ran. They are different tests, so the scores should not be added together.

**What went wrong in round 2.** All 14 misses are the same mistake. The partner paid 40%, 50% or 60% of a payment and nothing in the records said why. The answer key wanted "I don't know". Claude answered "part payment" 14 times out of 16, often noting that the records gave no reason. A part payment is what had been planted, so the guess was right, but it was stated as a finding. The arithmetic check could not catch this, because the amounts did add up.

**What worked.** Without notes, Claude still matched every combined settlement and netted refund (90 of 90 items) from amounts, dates and businesses.

**How it was run.** Through Claude Code, with one fresh agent per ledger, not through the API, so there is no bill to report (an estimate is below). Each agent was told to use only its own case folder, which held no answers. The logs of all 50 runs, including the later ones below, were checked and none opened the project code or answer keys. That is weaker than a locked-down environment. Each ledger was run once per version.

## The fix: separate "how much" from "why"

Every finding now answers two questions ([stuckmoney/investigate.py](stuckmoney/investigate.py)):

| Field | Rule |
|---|---|
| `variance_amount_minor` | How much is missing. Must equal the ledger balance |
| `evidenced_cause` | Why. Either the items offset to exactly zero and are the kinds that cause leaves behind, or a partner record about that payment is quoted word for word and mentions the cause |
| `suspected_cause` | A guess, labelled as one |

| | Round 2, original | Same 15 ledgers, re-run | **10 unseen ledgers** | 5 new ledgers, notes visible |
|---|---|---|---|---|
| Unexplained items right | 106 of 120 | 120 of 120 | **75 of 75** | 50 of 50 |
| Confident but wrong | **14** | 0 | **0** | 0 |
| Part payments with no stated reason, left as "I don't know" | 2 of 16 | 16 of 16 | **9 of 9** | none in this set |
| Part payments with a note, still identified | none in this set | none in this set | none in this set | 4 of 4 |

The unseen ledgers are the fair test: the re-run used the ledgers where the mistake was found. Instructions and checks were committed before each run. Nine cases is a small number, and the same simulator made them.

**Attacking the check.** Claude passed the check first time in all 30 new runs, so the runs say nothing about whether the check works. To find out, `python run.py attack` feeds it claims known to be false, each with the right amount:

| False claim | Accepted before | Accepted now |
|---|---|---|
| No quote, invented quote, another payment's quote, or a general notice | 0 of 4,364 | 0 of 4,364 |
| Real quote about the right payment, used for the wrong cause | **176 of 176** | 0 of 176 |
| Items that offset to zero, given the wrong cause | **60 of 60** | 0 of 60 |

The check now needs a word about the cause in the quote, and the right kinds of items in an offset. It still matches words and does not understand them: "NO RESERVE HELD" would pass as evidence of a reserve. That is why a person approves every fix.

**What it would cost.** About USD 0.09 per item, or USD 0.72 per ledger, from the token records of 30 runs at API list prices ([details](results/claude_cost.json)). This is an estimate, not a bill, and most of it is Claude Code's own overhead of about 100,000 tokens per call. Only the items SQL can't explain reach Claude, about 4% of open items in these ledgers. SQL costs almost nothing per item, so any pattern that repeats should become a rule.

## Version 2: turning a finding into a rule

Part payments were the pattern Claude over-claimed, so they became a SQL rule ([sql/checks_v2.sql](sql/checks_v2.sql)). It needs two things: the partner's note says it is a part payment, and the open balance equals the payment minus what was settled. With no note, it stays silent.

The rule was committed before being scored on 20 fresh ledgers (3,787 open items):

| | Version 1 | Version 2 |
|---|---|---|
| Part payments found | 0 of 15 | 15 of 15 |
| Incidents fully explained | 165 of 221 | 180 of 221 |
| Confident but wrong | 0 | 0 |
| Part payments claimed when notes are removed | 0 | 0 |

The rule matches the wording my simulator uses ("PART 1 OF 2"). Real partners word this differently, so it would need their actual formats. All results above this section use version 1, whose rules are unchanged.

## Version 3: exact matches don't need Claude

When a partner takes a refund out of a settlement, the two open balances cancel exactly, so plain SQL can find them ([sql/checks_v3.sql](sql/checks_v3.sql)). It works without the partner's note, and refuses to guess when two refunds fit one payment.

The rule was committed before being scored on 20 more fresh ledgers (3,781 open items):

| | Version 2 | Version 3 |
|---|---|---|
| Netted-refund items found | 0 of 50 | 50 of 50 |
| Correct cause named | 159 of 218 | 184 of 218 |
| No evidence of a cause, correctly left unexplained | 13 of 218 | 13 of 218 |
| Confident but wrong | 0 | 0 |
| Items left for investigation, notes visible | 142 | 92 |

Results were the same for netted refunds with the notes removed. As with every rule here, the same project wrote the fault and the rule. [How it decides and where it would fail](docs/refund_rule.md).

## Scale

One ledger with 167,994 payments, 986,011 ledger entries and 32,011 open items, SQLite on a laptop:

| Seconds | Before | After |
|---|---|---|
| **All checks together** | **86.0** | **16.8 and 18.5** (two runs) |
| Missing events | 13.3 | 0.02 |
| Wrong references | 8.6 | 0.01 |
| Wrong business | 7.3 | 0.02 |
| Normal waiting | 7.2 | 0.04 |

Single checks were timed one at a time. After the fix they read summaries that are already built. [All timings](results/benchmark.json).

**What was slow.** The query plan showed that each check regrouped the whole ledger again, because `open_items` and `producer_vs_ledger` were views.

**The fix.** Those summaries are now computed once, stored as tables and indexed. No rule changed: old and new SQL gave the same answer for every item on this ledger and on all the test ledgers.

**What is slow now.** Building the two summaries is most of the remaining time. In production they would be updated as entries arrive, not rebuilt.

These timings are from one laptop, with synthetic data. `python run.py benchmark` repeats it.

## Finance reports (SQL)

`python run.py report` runs [sql/reports.sql](sql/reports.sql) on one ledger and saves CSVs that open in Excel or Tableau:

| Report | Answers |
|---|---|
| [kpi_summary](outputs/kpi_summary.csv) | How much is open, and how much needs action? |
| [net_vs_gross](outputs/net_vs_gross.csv) | Where does a small net balance hide large errors? |
| [stuck_by_cause](outputs/stuck_by_cause.csv) | What is causing it? ([chart](docs/stuck_money.svg), version 1 rules) |
| [ageing](outputs/ageing.csv) | How late is it? |
| [exposure_by_merchant](outputs/exposure_by_merchant.csv) | Which merchants are affected? |
| [worklist](outputs/worklist.csv) | What should someone fix first? |

## Run it

Python 3.12, nothing to install:

```
python run.py demo          # one ledger and what is stuck in it
python run.py report        # CSV reports and the dashboard
python run.py test-sql      # the SQL results above
python run.py compare-code  # re-score the saved Claude runs
python run.py attack        # feed the evidence check false claims
python run.py test-sql-v2   # version 1 against version 2
python run.py test-sql-v3   # version 2 against version 3
python run.py benchmark     # about a million ledger entries, takes about a minute
python -m unittest discover -s tests
```

To repeat the Claude test in Claude Code, use `python run.py export-cases FOLDER`. There is also an API version, which has only been tested with a stand-in for the API: [the Colab notebook](notebooks/claude_run.ipynb) needs an API key, uses `claude-opus-5-6`, stops at a set budget, and records the actual cost. If a safety filter declines a request, the API may retry it on another Claude model; the results list every model used.

## Limits

- Every fault was planted by this project. No one else has tested it yet. [Instructions for a blind test by pull request](friend/README.md) are ready.
- All data is synthetic. [What is real and what is assumed](docs/ASSUMPTIONS.md).
- There is no bank statement in the model, so it can't confirm that cash arrived.
- No foreign exchange, reserves, partial payouts, or currencies with three decimals such as KWD.
- Claude is not needed for exact offsets. Netted refunds are now a SQL rule. Combined settlements could be too.
- The list of causes Claude chooses from includes the planted ones, which makes its task easier than real life.

## Repository

```
sql/schema.sql              ledger, partner and calendar tables
sql/checks.sql              version 1 rules, frozen before testing
sql/checks_v2.sql           the part-payment rule added later
sql/checks_v3.sql           the netted-refund rule added after that
sql/reports.sql             finance reports
stuckmoney/simulate.py      synthetic ledger
stuckmoney/faults.py        planted faults and the answer key
stuckmoney/pipeline.py      runs the checks and scores the answers
stuckmoney/investigate.py   Claude's tools, limits and checks
stuckmoney/offline.py       the same investigation through Claude Code
stuckmoney/reports.py       CSV exports and dashboard
stuckmoney/attack.py        false claims for testing the evidence check
stuckmoney/benchmark.py     timings at about a million entries
results/                    scores and saved Claude answers
outputs/                    reports for one ledger
docs/                       incident memo, assumptions, charts
friend/                     kit for someone else to plant faults
tests/                      32 tests, run on every push
```

## Who did what

**Suhani Singhal** chose the problem and the finance setting, had the project reviewed by others, and chose which criticisms to act on. The evidence split, the scale test, the peer test, the unseen-ledger test and the netted-refund rule came from those reviews.

**Claude Code** wrote the code, the SQL, the tests and this README, and ran the experiments.

[MIT license](LICENSE)
