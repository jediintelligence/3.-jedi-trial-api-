# Restore procedure

Forward-only: nothing is dropped or overwritten. The damaged data stays for inspection.

1. **Stop writes.** Render, jedi-trial-api, Settings, Suspend Web Service.
2. **Revert to the tag.** `git revert --no-commit <tag>..HEAD && git commit`, then push.
3. **Restore the tag snapshot** into a new schema:
   `DATABASE_URL=... python snapshot.py restore <snapshot.json> bettruth_r1`
   Check the printed chain status is VERIFIED (EMPTY if nothing was locked).
4. In Render's Environment set `DB_SCHEMA=bettruth_r1`, then resume the service.
5. Read the log: `[db] backend=postgres; rows: ...` must match step 3, and
   `/self-test` must show the chain as it was.

Take a snapshot at each tag: `python snapshot.py take <file>.json`.
Keep snapshot files out of this repo.
