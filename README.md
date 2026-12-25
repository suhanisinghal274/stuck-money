# Where is the money stuck?

[![Tests](https://github.com/suhanisinghal274/stuck-money/actions/workflows/ci.yml/badge.svg)](https://github.com/suhanisinghal274/stuck-money/actions/workflows/ci.yml)

**SQL controls that find stuck payment money and say why, on a synthetic ledger covering Singapore, Malaysia and Japan. Claude investigates only what the SQL cannot explain.**

| Question | Result on test ledgers |
|---|---|
| How much can fixed SQL rules explain? | 151 of 219 incidents, with 0 false alarms on 3,092 healthy items |
| Does Claude help with the rest? | Yes: 50 of 50 items with the partner's notes, 106 of 120 without them |
| Where did Claude fail? | 14 times it stated a likely cause as fact when the records gave no reason |
| What changed because of that? | A new SQL rule, which found 15 of 15 part payments on fresh ledgers |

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
    I --> J{Amounts<br/>tie out?}
    J -- yes --> H
    J -- no --> K[I don't know]
    H --> L[A person approves the fix]
    K --> L
```

1. **Ledger.** Double entry, whole numbers in minor units.
2. **SQL rules.** One view per known cause in [sql/checks.sql](sql/checks.sql), plus the later part-payment rule in [sql/checks_v2.sql](sql/checks_v2.sql).
3. **Investigation.** Claude gets only the unexplained items ([stuckmoney/investigate.py](stuckmoney/investigate.py)).

Three explainable fault types have no version 1 rule on purpose: combined settlements, refunds netted off, and part payments. Each can become a rule once someone has seen it, as part payments did in version 2. The question is what happens the first time a new one appears.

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
| Claude makes up a number | Offsetting items must add to exactly zero; other causes are recalculated from source records |
| Claude gives a plausible but unproven cause | **Not fully controlled.** The arithmetic check can't catch it. See the 14 misses below |

Nothing here posts a correction. A person decides.

**Audit trail.** [outputs/worklist.csv](outputs/worklist.csv) lists every item needing action after the SQL step, largest first, with its cause, the evidence, which rule file decided, the date and the approval status.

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

## Version 2: turning a finding into a rule

Part payments were the pattern Claude over-claimed, so they became a SQL rule ([sql/checks_v2.sql](sql/checks_v2.sql)). It needs two things: the partner's note says it is a part payment, and the open balance equals the payment minus what was settled. With no note, it stays silent.

The rule was committed before being scored on 20 fresh ledgers (3,787 open items):

| | Version 1 | Version 2 |
|---|---|---|
| Part payments found | 0 of 15 | 15 of 15 |
| Incidents fully explained | 165 of 221 | 180 of 221 |
| Confident but wrong | 0 | 0 |
| Part payments claimed when notes are removed | 0 | 0 |

The rule matches the wording my simulator uses ("PART 1 OF 2"). Real partners word this differently, so it would need their actual formats. All results above this section use version 1, which is unchanged.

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
python run.py test-sql-v2   # version 1 against version 2
python -m unittest discover -s tests
```

To repeat the Claude test in Claude Code, use `python run.py export-cases FOLDER`. There is also an API version, which has only been tested with a stand-in for the API: [the Colab notebook](notebooks/claude_run.ipynb) needs an API key, uses `claude-opus-5-6`, stops at a set budget, and records the actual cost. If a safety filter declines a request, the API may retry it on another Claude model; the results list every model used.

## Limits

- Every fault was planted by this project. A [kit for someone else to plant faults](friend/README.md) is included but has not been used yet.
- All data is synthetic. [What is real and what is assumed](docs/ASSUMPTIONS.md).
- There is no bank statement in the model, so it can't confirm that cash arrived.
- No foreign exchange, reserves or partial payouts.
- The list of causes Claude chooses from includes the planted ones, which makes its task easier than real life.

## Repository

```
sql/schema.sql              ledger, partner and calendar tables
sql/checks.sql              version 1 rules, frozen before testing
sql/checks_v2.sql           the part-payment rule added later
sql/reports.sql             finance reports
stuckmoney/simulate.py      synthetic ledger
stuckmoney/faults.py        planted faults and the answer key
stuckmoney/pipeline.py      runs the checks and scores the answers
stuckmoney/investigate.py   Claude's tools, limits and checks
stuckmoney/offline.py       the same investigation through Claude Code
stuckmoney/reports.py       CSV exports and dashboard
results/                    scores and saved Claude answers
outputs/                    reports for one ledger
docs/                       incident memo, assumptions, charts
friend/                     kit for someone else to plant faults
tests/                      20 tests, run on every push
```

Built with Claude Code, which wrote most of the code. [MIT license](LICENSE).
