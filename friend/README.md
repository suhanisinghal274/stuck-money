# Break my ledger

You plant the faults and keep the answers. The checks have to find them blind. It takes about 30 minutes and needs only Python 3.12 and a SQLite viewer.

**One rule: no hints until the blind answers are committed.** Misses get published, not explained away.

## 1. Plant your faults

1. Fork the repository and make a branch.
2. Run `python run.py friend --start`. It writes a clean ledger to `build/friend.db`. Open it with any SQLite viewer.
3. Write your changes in `friend/faults.sql` as ordinary SQL. Change the ledger, the partner's lines, or both. Every ledger event must still have equal debits and credits.

Include at least one fault you think the project has not considered, and one where the records don't show the cause.

## 2. Write the answer key

List every balance your faults leave open in `friend/key.csv`:

| Column | What to write |
|---|---|
| `item_id` | `account`, `business` and `reference` joined with a vertical bar |
| `cause` | a name from `CAUSES` in `stuckmoney/investigate.py`, or `other` |
| `incident` | any label; use the same one for items with the same cause |

## 3. Open a pull request

Commit `friend/faults.sql` only. In the description, say how many faults you planted, but not what they are. Send the key after the first score is posted.

## 4. Scoring

1. The owner runs `python run.py friend --blind` on your branch and commits `results/friend_blind.csv`. The key does not exist in the repository yet.
2. You add `friend/key.csv` to the same pull request.
3. `python run.py friend` compares the two. The score is saved as it is in `results/friend_sql.json`.
4. Fixes go in a later commit, so the first score stays visible in the history.
