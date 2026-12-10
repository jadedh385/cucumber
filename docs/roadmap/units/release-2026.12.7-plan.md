# Release 2026.12.7 · plan

**Not a unit:** a small release of two changes already on `main`, neither with its own gate row.
**PRs:** #205 (S0 seed lot counted in vessels) and #148 (remove the `plants_add` flag and the `v2import` app) ·
**Status:** **G6 passed with notes, signed off by the Owner 2026-12-10.** Owner said "release now": Q1–Q5 answered with the defaults, once-a-week rule waived. Times are Bangkok (UTC+7).

Production runs `2026.12.6` (published 2026-12-09). Since then `main` holds two code PRs and no other code.
**Two migrations:** `batches.0004_seed_lot_may_count_vessels` (loosens a check constraint, changes no row) and
`plants.0008_remove_plants_add_flag` (deletes the flag, on or off, audited as System). **No new flag, no dependency.**

## What G6 asks, and how it applies

| Exit criterion ([gates.md](../gates.md#g6--release)) | For this release | Evidence |
|---|---|---|
| Verified backup taken immediately before release | The deploy takes `…-before-2026.12.7.dump`; `pg_restore --list` reads it | Release log |
| Migration run on production; rollback rehearsed on staging | Run by the deploy with the app stopped. Rollback is the previous tag; see "The way back" for the catch. Rehearsal below | Release log |
| Feature switched on (flag) and smoke-tested in production | No flag: live once deployed. Production already has `plants_add` on, so registration does not change for staff | Release log |
| SOP / user guide updated for any changed procedure | Nothing changed for staff except vessel counting at S0 (below); runbook import section already points to the U1.10b note | Docs diff |
| Staff told what changed | Staff note below | Published release |

## Risks the Owner should know

- **The way back switches plant registration off.** `plants 0008` deletes the flag. `2026.12.6` reads a
  missing flag as off, so after a rollback nobody can add a plant until we deploy `2026.12.7` again (or put
  the flag back, which I have **not** checked `scripts.flag` can do for a flag that does not exist; the
  rehearsal tests it). This is the case [the release runbook](../../runbooks/release.md#rolling-back-a-migration-that-only-loosens-a-rule-u112) warned about when it said to keep 0008 apart from 0007; 0007 is now released, so that reason is gone, but the old code's behaviour is not.
- **A vessel-counted S0 lot is the other thing the way back keeps.** `2026.12.6` refuses new vessel-counted
  S0 lots, and `migrate batches 0003` refuses once one exists. Rolling back leaves any such lot in place.
- **Two unverified items on #205** (its own test plan): E2E was not run, and moving or subculturing a
  vessel-counted S0 lot was not traced. Both are done in step 2 before production.
- **#148's suite note:** in the long run `test_every_timing_runs_without_a_refusal` and one phone e2e login
  test failed and passed alone. CI is green on `main`; step 2 runs the e2e on staging anyway.
- **The app is stopped for the deploy** (about 30–60 s). Both migrations lock briefly (5 s limit, then give up and change nothing).
- **Release spacing:** `2026.12.6` was published 2026-12-09; the [release process](../release-process.md) says at
  most once a week, so the earliest is **2026-12-16** unless the Owner waives it (done for U1.11 and U1.12).

## Owner questions

| # | Question | Default |
|---|---|---|
| Q1 | Merge this docs PR first, so it is on `main` before the draft? | Yes |
| Q2 | Staff note | The draft below |
| Q3 | Release day, given the once-a-week rule | 2026-12-16, outside lab hours; or earlier by waiver |
| Q4 | Version | `2026.12.7` |
| Q5 | Who deploys production? | Claude through `cucumber-server-remote`, Owner watching |

## Staff note (draft)

```text
Cucumber 2026.12.7 is live

New
- A seed lot (stage S0) can now be counted in vessels, for seeds too small to count that are split across
  vessels. Pick "vessel" as the count unit; the quantity is then the number of vessels.

Behind the scenes
- The old switch for adding plants and the V.2 import tool are removed. Adding plants works as before.

Questions? Ask Jade.
```

## Steps

1. Merge the docs PR (Q1). Run the *Draft release* workflow **once** from `main` on the day (Q3). The Owner edits the staff note (Q2). Don't publish.
2. **Staging rehearsal** (Claude, `cucumber-staging-remote`). First `cat ~/cucumber/staging/current` and record it.

   | # | Do | Expect |
   |---|---|---|
   | a | Deploy `2026.12.7` with the app stopped | "Updating the database (2 changes)", all protections on |
   | b | Save an S0 seed lot counted in vessels; then move and subculture it | Saved; the move and subculture work or are refused with a plain message (record which: this is the untraced #205 item) |
   | c | `flag staging list` | `plants_add` gone; registering a plant still works |
   | d | Run the E2E against staging (Owner runs it, Claude never sees the Access token) | 0 failed |
   | e | Deploy `2026.12.6`, typing **yes** once | Step 3 lists exactly `batches.0004_seed_lot_may_count_vessels` and `plants.0008_remove_plants_add_flag`; `Done` |
   | f | On `2026.12.6`: `/health/`, guards pass; try to register a plant; try `flag staging on plants_add` | Expect registration **refused**; record whether the flag command can bring the flag back |
   | g | Deploy `2026.12.7` again | "Updating the database (no changes)", protections on, registration works |

   If **e** lists anything else, answer no and stop.
3. **Production deploy** (Q5): `cat ~/cucumber/production/current` first (expect `2026.12.6`), stop the app (`dc stop app`),
   `scripts.deploy production 2026.12.7`. Expect "Updating the database (2 changes)" and
   "Done: production now runs 2026.12.7 (was 2026.12.6)". **Do not type yes** to any question on the way forward.
   Claude does not deploy production from an auto-mode session if the classifier blocks it: the Owner then runs the command.
4. **Smoke test:** `/health/` ok; login 200, no "Practice" banner; `pending_migrations` `{"pending": [], "unknown": []}`;
   `showmigrations batches plants` shows `0004` and `0008` applied; protections all on; `flag production list` has no `plants_add`;
   the register page `/plants/new/` opens signed in; an S0 vessel-counted lot saves (use a practice entry and delete or note it); no error in the app log.
5. Owner reads the batch form and the plant register in a browser, then publishes the draft; *Announce release* posts the staff note.

## The way back

Roll back only by deploying the previous tag, in an `ssh -t` session: `uv run --no-dev python -m scripts.deploy production 2026.12.6`.
Type **yes** only if step 3 lists exactly the two migrations above. Do not run `migrate` backwards and do not
restore a copy (it loses the day's work). Afterwards registration stays off until the forward deploy; say so to staff.

## Docs diff

- [Release runbook](../../runbooks/release.md) §4: add the 2026.12.7 line (two migrations, stop the app, the rollback catch), and extend "Rolling back a migration that only loosens a rule" with the 0004 case and the flag catch once the rehearsal confirms them.
- [Gate log](../gate-log/phase-1.md): one row, "Release 2026.12.7 / G6 plan, in progress".

## Results

Draft release `2026.12.7` made from `main` at `a6299db` on 2026-12-10 ([run 48469899606](https://github.com/jadedh385/cucumber/actions/runs/48469899606)); its staff section was replaced with the staff note above plus a "Removed" line for #148 in the technical notes.

- **Staging rehearsal (Claude, `cucumber-staging-remote`, 2026-12-10):**
  - a. `2026.12.6` → `2026.12.7` (1 min 28 s): "Updating the database (2 changes)", `pending_migrations` empty, `batches 0004` and `plants 0008` applied. My "stop the app" command failed (`IMAGE_NAME` missing); the deploy restarts the app itself and finished `Done`.
  - c. `flag staging list` is empty: `plants_add` is gone.
  - e. `2026.12.7` → `2026.12.6` (50 s): the prompt listed exactly `batches.0004_seed_lot_may_count_vessels, plants.0008_remove_plants_add_flag`; yes typed once (by `expect`, only on that exact list); `Done`.
  - g. `2026.12.6` → `2026.12.7` (39 s): "Updating the database (no changes)", protections on, `Done`. The first attempt lost its SSH link; the second said "Another deploy is running", and the earlier one had finished.
  - **Not run:** b (saving, moving and subculturing a vessel-counted S0 lot) and d (E2E, needs the Owner's Access token). f was checked by reading the code only: `register_plant` in `2026.12.6` refuses with `plants_add_off` unless the flag is on; whether `scripts.flag` can recreate a deleted flag was not tried.
  - **Read from code instead of run (the untraced #205 item):** move and subculture copy the parent's count unit to the new batch and refuse a destination with another unit (`events/moves.py`, `events/subculture.py`); nothing writes a unit that `batch_seed_lot_unit` refuses.
- **Production (Claude, `cucumber-server-remote`, 2026-12-10):** the app container stopped first, then `2026.12.6` → `2026.12.7`, "Updating the database (2 changes)", `Done` in 26 s. No yes typed.
- **Backup:** `2026-12-10-1118-before-2026.12.7.dump`, 257,722 bytes, `pg_restore --list` reads it (37 `TABLE DATA`).
- **Smoke test:** `/health/` 200 (public); `pending_migrations` `{"pending": [], "unknown": []}`; `showmigrations` has `batches 0004` and `plants 0008` applied; "All 171 protections on"; `flag production list` is empty; no error in the app log in the 5 minutes after the deploy. **Not checked:** signed-in pages (`/plants/new/`, the S0 vessel form) and the Practice banner.
- **Publish:** draft `2026.12.7` published at the Owner's request; *Announce release* [run 48471047422](https://github.com/jadedh385/cucumber/actions/runs/48471047422) succeeded.
- **Sign-off:** Owner, 2026-12-10, passed with notes. Notes: the staging S0 vessel save/move/subculture and the E2E were not run, and the registration-after-rollback check was read from code only (see above); the Owner's browser look was not recorded in this note.
