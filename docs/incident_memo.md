# Incident memo: FPX clearing, 28 October 2026

**Status:** draft for review. Synthetic data, test ledger 1001. No correction has been posted.

**Summary.** FPX partner clearing shows a net balance of only MYR -441.40, which looks minor. It hides two separate problems that partly cancel: one settlement file posted twice and another that never arrived.

| | File posted twice | File never arrived |
|---|---|---|
| Settlement date | 20 October | 23 October |
| Payments affected | 26 | 9 |
| Clearing balance | MYR -4,715.30 | MYR +2,753.90 |
| Days late | 8 | 5 |
| Merchants | 3 | 3 |
| Effect | Bank cash overstated by MYR 4,691.64 | Money due from the partner is not confirmed |

The rest of the net balance is MYR 1,520.00 of normal payments not due yet, and one payment booked to the wrong merchant, which nets to zero.

**How we know**
- All 26 settlement lines from the 20 October file have two ledger events each. The partner sent one line for each.
- No FPX file exists for 23 October, although 9 payments were due that day. 23 October was a working day in Malaysia.

**What we don't know**
- Why the file was loaded twice.
- Whether the partner failed to send the 23 October file or we failed to receive it.
- Whether the MYR 2,753.90 reached the bank. The bank statement is not in this data.

**Recommended actions**
1. Post reversing entries for the 26 duplicate events, after a second person approves them. Don't edit or delete the originals.
2. Ask the partner to confirm or resend the 23 October file, and check the bank statement for the deposit.
3. Reject any file whose ID has already been loaded.
4. Alert when an expected file is missing by the end of its due day.
5. Report clearing by gross open items as well as net. The net figure alone would have hidden both problems.

**Reproduce it:** `python run.py demo --seed 1001`
