# Break my ledger

You plant the faults and keep the answers. I see them only after my checks have run.

1. `python run.py friend --start` writes a clean ledger to `build/friend.db`. Open it with any SQLite viewer.
2. Put your changes in `friend/faults.sql` as ordinary SQL. Change the ledger, the partner lines or both.
   Every ledger event must still have equal debits and credits.
3. List every balance your faults leave open in `friend/key.csv`:
   - `item_id` is `account|business|reference`
   - `cause` is one of the names in `CAUSES` in `stuckmoney/investigate.py`
   - `incident` is any label; use the same one for items with the same cause
4. `python run.py friend` scores the SQL checks. Add `--claude` to include the investigation.

Please include at least one fault you think I have not considered, and one where the records don't show the cause.
