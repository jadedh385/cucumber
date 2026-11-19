# V.2 history import: what it would take (exploration, 2026-11-18)

**Status:** findings only. No code, spec or tracker was changed. Written to help the Owner decide whether to reverse T-5.
**Evidence:** `Plant Inventory V.2 - Inventory.csv` (the one V.2 tab seen so far; 107 data rows, 19 real columns), `events/models.py`, `events/projection.py`, `events/reviews.py`, `events/services.py`, `core/db_rules.py`, SOP §4, §5, §8, §9, decisions T-1, T-5, D-14, D-22, D-23.
**Update (same day):** the Owner added `Product Plants - genus.csv` (17 rows) and `Product Plants - product_plants.csv` (75 rows), and said to **assume every plant in the Inventory tab is in the Lab**. There is no Product Acquisition file; I do not know if that tab exists. See §1a.

> The sample CSV is real business data, untracked, in the repo root, and the repo is public (see `.gitignore`: G5 screenshots). It is not ignored, so a `git add -A` would publish it. This note quotes only row numbers, SKU codes already in the SOP, and aggregates.

## 1. What V.2 records over time

The Inventory tab is **one row per state snapshot of a batch**, appended over time. Columns that matter:

| Column | What it holds (as found) |
|---|---|
| `No.` | Row number. Sorted as text in the export (10, 11, … 2, 20); 9 and 93 are missing. |
| `SKU`, `Batch` | A plant and a batch number *within the SKU*. Not a unique batch key: the same SKU+batch+stage number is reused for different groups (see §2). |
| `Initial Quantity` → `Updated Quantity` | Count before and after this row. |
| `Contamination (Unit)` | Equals `Initial − Updated` on all 21 rows where the count fell. Nothing else ever lowers a count. |
| `Stage` | P0 / P1 / P2 only (58 / 32 / 17 rows). |
| `Former Batch` | Filled on 8 rows only. 2 of the 8 point at their own batch number. |
| `Sub-culture Date`, `Updated Date` | Blank sub-culture date on 25 rows. Date formats are mixed (`1/9/2026`, `05/10/2026`, and rows 64–65 typed month-first). |
| `Media Current` | Blank on 3 rows. |
| `Staff` | `Gene` on all 107 rows. |
| `isActive` | Does not match "count > 0": 6 batches whose last row has stock say `No`. |
| `Week`, `Week Number` | **Unreliable.** Row 62 (6 Oct) says "Jun Week 2", rows 103–105 (12 Nov) say "Dec Week 2". Do not import them. |
| `Notes`, `Delta`, cols 20–24 | `Notes` is empty on every row. `Delta` has 2 stray values. Cols 22–24 are a pasted column dictionary, not data. |

**Not in this tab at all:** location (the Owner says assume Lab), count unit, container type, who bought or sold, any sale, any death other than contamination, any close.

**Span:** 19 Aug to 14 Nov 2026. 60 SKUs, 79 SKU+batch pairs, current total about 610 units.

### 1a. The two Product Plants files, and the Lab assumption

**Assumption (Owner):** all Inventory-tab stock is `Lab`. That settles location for those 107 rows (D-14 Lab = old Lab + old Nursery). Stage is still needed (Lab requires one; P0/P1/P2 are present). It does **not** cover the old Land stock (about 47 *Hoya*, SOP §1), see below.

**`product_plants.csv`** (75 plants): columns `SKU, Genus, Cultivar, Introduction Date, Column 1`. It is a **registry snapshot, not a history**: one row per plant, no status, no source, no vendor, no counts. What it gives and what it does not:

- All 60 Inventory SKUs are in it; names match exactly. 15 plants have no Inventory row (stock zero or never tracked). They load as plants with no batch, but what status? There is no status column, so `Candidate` versus `Collection` is a decision.
- `Introduction Date` is a date per plant (2 blank), 8 Aug 2026 and earlier. It could go into a note; Cucumber has no field for it.
- `Column 1` is stray: `contaminated` on DSP005 (no stock, no date) and MON003 (which has stock). A note, not data.
- 74 of 75 names start with the genus word, so they all fail U1.1 AC8 and need the leading word stripped. The one exception is the *Philodendron* unknown, already named `Philodendron Sp`; **no `???` exists in this file**, so the rename map in U1.10a Q4 may be empty.
- No duplicate names after case, space and quote normalising. No duplicate SKUs. All SKUs are 3 letters + 3 digits.
- `Monstera` rows (8) say genus `Monstera`, while `genus.csv` says `Monstera Deliciosa` for code `MON`. Rule 1 (genus code must match genus) needs one answer.

**`genus.csv`** (17 rows, `Genus, Genus_Code`): feeds the genus list. Faults: `Dionaea Muscipula` is a species used as a genus; `Welwitschia ` has a trailing space; `Dischidia` and `Hoya` have **no plants in `product_plants.csv`** and no Inventory rows.

**Hoya is a gap.** The SOP and spec AC9 say about 47 *Hoya* sit at the old Land site (now `Nursery`). No file I have holds them: no `HYA` SKU, no plant row, no count. So the "all in Lab" assumption cannot apply to them, and the opening balance for them has no source yet.

**Still needed:**
1. Whatever holds the *Hoya* stock (a count and a location), if it exists.
2. What `Updated Quantity` counts at each stage: vessels or plants (D-22).
3. Status of the 15 plants with no stock, and which of the 75 are `Pipeline` (SOP §9 filter `product_pipeline`; I see no such column).

## 2. For each Cucumber action: does V.2 say it happened?

| Action | Verdict | Why |
|---|---|---|
| **Intake** | **Yes, mostly.** 71 rows start at `Initial = 0`: 50 at P0 (new species), 12 at P1, 9 at P2. P0 is plausibly an outside intake. The 21 at P1/P2 with no `Former Batch` have no recorded source: could be a subculture whose parent was never logged. | Intake needs only a quantity and a date. |
| **Count** | **Yes.** Every row is a snapshot, so `Updated Quantity` on `Updated Date` is a count. | The safest representation, see §4. |
| **Contamination** | **Yes.** 21 of 21 drops equal the contamination column. Media is on 104 of 107 rows. | Needs a reason code (`REASON_REQUIRED`); one would have to be chosen, not read. |
| **StageChange** | **Partly.** A stage differs between rows inside one SKU+batch only 3 times, and one of those is two different groups sharing a batch number (PHL003 batch 003: P1 18, then P2 8, then P1 18→17). Most real stage changes appear as a *new batch number* with `Former Batch` set (rows 87–91, 99, 100, 102). | Whole-group moves look like new batches, not stage changes. |
| **Transfer** | **Weak.** Same pattern: a new batch with `Former Batch`. The old batch is never reduced; it just goes `isActive = No`. No `qty_out` is recorded. | We would invent the out side. |
| **Subculture** | **No.** Six rows rise on an existing batch (e.g. row 28: 30→55; row 92: 7→90). V.2 cannot say whether that was a subculture, a late count, or added stock. A Cucumber Subculture needs `parent_batch_id` and units used on the parent. V.2 has neither. | Inventing it breaks rule 5 and the multiplication factor (D-24). |
| **Split** | **No.** Nothing in the data. | |
| **Loss** | **No.** V.2 has no non-contamination death column. | |
| **Out / Sale** | **No.** No sale or giveaway is recorded in this tab. | |
| **Close** | **Inferred only.** 5 SKU+batch pairs end at 0, and `isActive` is unreliable. | Closing is a decision, not a fact in the file. |
| **Quarantine / Release** | **No.** | |

**Lineage is not recoverable.** The SOP §9 baselines ("PHL001 5 → 55", "PHL003 8 → 66") do not match any one batch in this tab. 5 is batch 001 and 55 is batch 002; 66 equals batches 002 plus 003 (48 + 18). That is an inference from the sample, but it suggests the baselines were read across batches. A Cucumber multiplication factor computed from V.2 history would be wrong in the same way, so the history cannot deliver the metrics that need lineage.

**Identity is shaky.** Ordered by date, SKU+batch gives 3 broken chains in 28 continuations; adding stage gives 1 (DNM001 002: 17 → 7, row 23 then row 92). The remaining 25 continuations are consistent. Rows entered out of order (No. 90 is dated 1 Sep) mean `No.` is not a time order; `Updated Date` is.

## 3. Letting the database accept backdated imported events

**Facts that shape the options**

- `event_within_7_days` is a **CHECK constraint**, not a trigger, and Correction is already exempt from it (`events/models.py:187`). CHECK constraints apply to every role, including `cucumber_owner`. A role-only exception means rewriting the constraint.
- `recorded_at` is stamped `now()` by a trigger. For an import, **leave it alone**: it truthfully says "entered on import day, happened on 19 Aug". Only the 7-day check needs to move.
- 99 of 107 rows are older than 7 days (counting back from 18 Nov). Only 8 are inside the window. So the 7-day rule matters for almost all of the history.
- Tests and migrations run as `cucumber_owner` (`settings.py:163`). A rule that says "owner may skip the window" would make the existing 7-day tests pass for the wrong reason.
- Backups restore rows through the same constraint. A check that reads a session setting would **fail on restore**; the exemption must be a property of the row.

**Compare**

| | A. Narrow migration exception | B. Import-only table | C. Load as Corrections |
|---|---|---|---|
| **How** | Add `entered_via = 'import'` as a third value; change `event_entered_via_valid` and `event_within_7_days` to exempt it; add an insert trigger (same pattern as `cucumber_owner_only`) so only the owner role can write `import` rows. | New table (say `v2_history_rows`), append-only, read-only to the app. Nothing touches `events`. | Write each event dated today, then a Correction restating `occurred_at` to the V.2 date. The existing `CorrectionDateField` already allows this for reviewers. |
| **Schema change** | 1 migration, 2 constraints, 1 trigger, the guard list in `core/expected.py`, the model choices. | 1 new table + migration + grants. | None. |
| **Do events enter live_count?** | Yes (this is the point). | No. | Yes, via `effective_events`. |
| **Main risk** | The rule is weakened for the owner path. A future bug or a leaked owner connection could write backdated rows with `import` and no review. Mitigated by the trigger and by G4 checks, but the app and the guard check must both be updated or the guard reports a mismatch. | Two histories. Any report, metric or future export that wants the full story must read both. It is the "notes" option with columns. | Permanent false record: the Intake says "happened today" with a Correction saying otherwise, for every one of ~200 imported events. Anything reading raw `events` instead of `effective_events` sees the wrong date. Doubles the rows. Needs a Correction reason (reference lists change by migration, so likely a migration anyway), and `correct` refuses non-open batches, so any Closed batch must be loaded open then closed. |
| **Reversible?** | A later migration can remove the exemption, but imported rows stay (append-only). | Drop the table. | Rows stay forever. |

**My reading:** A is the smallest *safe* way to get real history into `events`. C needs no migration but misuses the Correction mechanism for something that is not a mistake, and it is the worst for an auditor. B is safe but is not "history in Cucumber".

## 4. How imported history interacts with the rest

- **`live_count`.** The projection is "the latest count wins, then add events after it" (`projection.py:63`). If every V.2 row is loaded as a **Count** at its `Updated Date`, `live_count` equals the last V.2 snapshot by construction, and the 1–3 broken chains do not drift. If rows are loaded as flows (`qty_in`/`qty_out`), a broken chain gives a wrong total. A Count-only history gives a correct total and a thin story: batch page "difference" columns (`count_differences`) will show the jumps. **Recommend Count + Intake + Contamination only**, never an invented Subculture or Transfer.
- **"Entered late" and "Dated before a count".** Both are computed only for events *waiting in the review queue* (`reviews.py:313`). If every imported event gets an Admin review row (the existing Admin auto-review, `review_admin_entry`), none ever reach the queue and neither flag shows. If the Owner prefers imported events to be reviewable, every one would show "Entered late" (recorded − occurred is far above 24 h), and any later event dated before an imported count would show "Dated before a count". That would bury real work, so auto-review it.
- **The review queue (U1.8).** The queue holds events with no review row. Imported events with review rows add nothing to it. A real risk is the reverse: 100+ events appearing in the queue if the review rows are skipped, which breaks S8 in the spec.
- **Lineage (`parent_batch_id`).** A Lab batch from a subculture must have a parent (rule 5, `batch_needs_parent`). V.2 gives no parent. Every imported batch would be `origin = intake` with no parent, and the 8 `Former Batch` rows would stay unlinked. Rebuilding them is a guess for the 6 that are not self-referencing, and wrong for the 2 that are.
- **Count units (D-22).** History makes this *harder*. A batch has one fixed `count_unit`, so a V.2 series that mixed vessels and plants over time (a batch that was 55 vessels at P1 and 55 plants at P2) cannot be represented unless the Owner says what each number counts at each stage. The sample cannot tell. Same blocker as Q5, multiplied across every row.
- **Staff.** All 107 rows are `Gene`. Every imported event needs a `staff` and `recorded_by` user. Is there a Cucumber account for them, or are all events attributed to the Admin?
- **Reconciliation (AC16).** History adds a second proof: the final Count per SKU+batch must equal the opening balance T-5 would have loaded. That is a good check, and it is cheap once the history is mapped.

## 5. The cheap alternative: V.2 history as read-only notes

**What it takes.** The importer already reads these rows for the opening balance. Add: for each plant, render its V.2 rows into text (date, before → after, stage, media, contamination) and store it in `plants.notes` (exists, `plants/models.py:87`). Or put a short per-batch summary in the opening `Intake` note, which is capped at 500 characters (`LONGEST_NOTE`), so a per-batch note is a one-line summary, not the history. No migration, no constraint change, no new risk. I did not check whether the plant page already shows `notes`; that is the one thing to confirm.

**What it gives.** Staff and the Owner can read what happened on the plant page without opening the sheet. Cost: about a day on top of the T-5 importer.

**What it does NOT give.**
- No projection, no metrics (§8): contamination rate by media/SKU/week, days in stage, weeks-to-saleable, multiplication factor.
- No search, filter or sum across history.
- No "count before this date" for a past day.
- Text, not data: a note is not corrected or voided like an event.

**Honest limit:** history in `events` would not give most of those metrics either, because lineage, location and unit are missing (§2, §4). The only real metric gain is contamination by SKU, media and week, from 21 rows by one staff member. That is thin.

## 6. Recommendation

> **Superseded by the Owner's DG-1 answer (see §7):** history is wanted, with no database change. The reasoning below still holds for what is lost.

**Stay with T-5, and add the notes layer (§5).** Do not import history into `events`.

Reasons, in order of weight:
1. **V.2 cannot say what several actions were.** Subculture, Transfer, Split, Loss, Out and Close would all be inventions, and lineage cannot be rebuilt. What remains (Intake, Count, Contamination) is the least interesting part.
2. **The cost lands on the riskiest unit.** Option A changes a database rule (constraints, trigger, guard list) on a unit that already carries the production write, and the data is dirty (mixed date formats, reused batch numbers, 3 of 28 chains broken).
3. **The unit was already marked L and blocked on facts you hold** (location, count unit). History multiplies that work.
4. **The value is small.** I could not find a metric the history would unlock that the sheets, kept read-only, do not already give.

**Rough effort (estimates, not measured):**

| Choice | Extra on top of the T-5 importer |
|---|---|
| Notes only | about 1 day |
| Full history via option A | about 5–8 working days: row-to-event mapping and its decisions, a migration + trigger + guard + G4 review, history fixtures, a reconciliation of history to opening balance, a rehearsal on a production copy. More if the other two tabs also hold history. |
| Full history via option C | about 3–5 days, no migration, but the permanent audit cost above. |

**The decision to record (if you stay):** extend T-5 with: *"V.2 history is not imported as events. Each plant gets a read-only V.2 history note generated from the Inventory tab at import; the sheets stay as the source of record."* If you reverse T-5 instead, record: which actions are imported (recommend Intake, Count, Contamination only), option A as the mechanism, who the `staff` is, and that history events are auto-reviewed.

## 7. Importing history with no database change (Owner's direction)

**Direction:** map V.2 into the current actions, close match is fine, incomplete is fine, even *earliest Intake + latest Count per plant* is enough. No migration.

**What the code allows with no change.** The 7-day rule blocks any new event dated older than 7 days, except a **Correction**, which is exempt (`events/models.py:187`). The seeded Correction reason **"Wrong date"** already exists (`references/migrations/0002_seed.py`), so no reference-list change is needed. So a dated event is two writes: the event dated import-day, then an Admin Correction restating `occurred_at`. Rules that bite: the batch must be open; a Count may not come first in a batch (`count_before_start`), so correct the Intake before the Count; the Admin's own saves are auto-reviewed (no queue); the correction `note` holds the V.2 row number (500 characters at most).

**What it costs (unchanged from §3, option C):** the original row keeps `occurred_at = import day` for ever; the effective date lives in the Correction. Reports that read `effective_events` are right; anything reading raw `events` sees the import day. `recorded_at` is the import day either way, which is true.

### Ways to break it down (pick a tier, then a grain)

**Tier (how much goes in `events`):**

| Tier | Per batch | Events (about, for 79 batches) | Dates real? | DB truth |
|---|---|---|---|---|
| **T0** | Opening Intake today (T-5) | 79 | No | Clean |
| **T1** | T0 + a history line in the note: first date, first qty, contamination total, V.2 rows | 79 | In the note only | Clean |
| **T2** | **Earliest Intake + latest Count**, each dated by a "Wrong date" Correction | 79 × 2 + 79 × 2 corrections, about 316 | Yes | Raw rows say import day |
| **T3** | T2 + one Contamination event per V.2 drop (21 rows, 130 units) | about 360 | Yes | Same, and needs a contamination reason (not checked) |
| **T4** | Every V.2 row as an event | about 500+ | Yes | Needs Subculture/Transfer/Loss invented: **not recommended** |

T2 captures all but **7 of 107 rows**: they are the middle rows of the few batches with three snapshots. Those 7 are summarised in the note.

**Grain (what counts as one batch):**

| Grain | Groups | Notes |
|---|---|---|
| Per plant (SKU) | 60 | Cannot work: 14 of 57 plants with stock hold it in more than one batch or stage (9 in more than one stage), and a batch has one stage. |
| Per SKU + batch | 79 | Merges the few reused numbers. |
| **Per SKU + batch + stage** | **82** | Matches what V.2 seems to mean (PHL003 batch 003 is two groups). Recommended. |

**Which batches:** 74 to 77 of the 82 have stock in their latest row. The other 5 end at 0. Choose: skip them (spec Q6 a) or load them closed.

### How each field maps (close match)

| Cucumber field | From V.2 | Status |
|---|---|---|
| Plant | `SKU` ↔ `product_plants.csv` | Clear (60 of 60 match) |
| Location | Assumed **Lab** (Owner) | Clear, except Hoya (DG-3) |
| Stage | `Stage` on the latest row | Clear |
| Intake qty | Earliest row's `Initial` if above 0 (11 batches), else its `Updated` | Clear; the 11 are stock that pre-dates the sheet |
| Intake date | Earliest row's `Updated Date` (always present) | Clear after fixing the 2 month-first rows (64, 65) |
| Count qty and date | Latest row's `Updated Quantity` and `Updated Date` | Clear |
| Media | `Media Current` of the earliest row | **3 blanks** (rows 2, 3, 4: PHL003, PHL001, DSP001, batch 001, P2, 19 Aug). **Settled (Owner, 2026-11-18): the 3 blank rows use `G001`** (already seeded). |
| Count unit, container | Not in V.2 | **Undefined** (DG-4) |
| Staff | `Gene` on all rows | **Undefined** (DG-9) |
| Batch identity | `Batch` + `Stage` | **Undefined** (DG-8) |
| Plant status (15 with no rows) | Not in V.2 | **Undefined** (DG-5) |
| Parent batch | `Former Batch` (7 batches) | **Leave out:** put in the note |

**Safe to leave out:** `Week`, `Week Number` (wrong), `Delta`, `Notes` (empty), cols 20–24 (a pasted dictionary), `isActive` (derive from the last quantity), `Sub-culture Date` (use `Updated Date`), every middle row (summarised), contamination detail (total in the note), and lineage.

**Settled since:** DG-3 to DG-6, DG-8, DG-9, the 3 blank media rows (`G001`). **Still open:** DG-12 to DG-20 below.

## Decision gates (open, waiting for the Owner)

Answer in the last column. "Blocks" says what cannot be written or proved until it is answered. Nothing here is recorded in `decisions.md` yet; if you want that, each gate becomes a row there (status Open), and T-5 gets a log line only if you reverse it.

| Gate | Decision | Options | Recommendation | Blocks | Owner's answer |
|---|---|---|---|---|---|
| **DG-1** | Keep or reverse **T-5** (start clean) | a) Keep T-5 + generated V.2 history note per plant. b) Keep T-5 exactly. c) Reverse: import Intake, Count and Contamination events. | **a** | The shape of U1.10a (importer size, any migration). | **Import history, no database change; close match is enough (Owner, 2026-11-18).** Reverses T-5; see §7. **Tier: T2, earliest Intake + latest Count per batch (Owner, 2026-11-18). Grain: SKU + batch + stage, 82 batches (Owner). Zero-stock batches (5): skipped, plant kept, history in the note (Owner).** |
| **DG-2** | *Only if DG-1 = c:* how backdated events pass the 7-day rule | a) Owner-only `entered_via='import'` (migration + trigger + guard list). b) Import-only table. c) Corrections. | **a** | A migration and its G4 review. | **Not applicable:** no database change, so option C (Corrections) is the only route to real dates. |
| **DG-3** | **Hoya stock** (about 47, old Land, now `Nursery`) has no source in the three files | a) You give a list (count, SKU, location). b) Count it again and load by hand after go-live. c) Drop AC9 from U1.10a. | **a** | AC9, the reconciliation total, any `HYA` plants. | **Changed (Owner, 2026-11-18): Hoya is imported at a later stage, not in the first U1.10a load.** U1.10a AC9 and the reconciliation total then exclude Hoya; the later load is either an importer top-up (AC13) or staff entry through the app once `plants_add` is on. The `HYA` genus is already seeded. |
| **DG-4** | **What a V.2 count means** per stage (D-22) | a) A mapping table you fill in: stage → `vessel` or `plant`, container, plants per vessel. b) Everything `plant`. c) You mark each row. | **a** | Every batch's `count_unit` and `container_type`; U1.10a Q5. | **A mapping table by stage** (P0, P1, P2 → vessel or plant, container, plants per vessel); the Owner still has to fill in the values. **Settled (Owner, 2026-11-18):** all batches at P0/P1/P2 are Lab, count unit `plant` (1 plant per vessel), container `250 ml flask`; genera ANT, WWS, CBD, CSC (11 batches, at P0/P1) are count unit `seed`, container `disposable cup`, V.2 number kept as the seed count (the Owner first said 1 mg, then chose `seed`). Still to fill: `plants_per_vessel` is not used (unit is `plant`). **Consolidated (Owner, 2026-11-18):** the 11 seed-genus batches (ANT, WWS, CBD, CSC) get **one opening Intake at the final V.2 count** (tier T0, dated the import day, no date Correction, no separate Count); their V.2 path goes in the batch note. Only ANT003 batch 001 has more than one row (18, 26, 24; final 24, contamination 2 in total); the other 10 already have one row each. Final counts total 57 seeds. **Stage: `S0` (Owner, 2026-11-18)**; V.2's P0/P1 goes in the batch note. |
| **DG-5** | **Status of the 15 plants with no Inventory row** (e.g. ALC001, DSP004, PGC001) | a) `Collection`, no batch. b) `Candidate`. c) Skip. d) Decide per plant. | **d**, default `Collection` | AC3/AC4, rule 3 (a `Candidate` has no batch). | **`Collection`, no batch (Owner).** Not yet checked: that the app allows a `Collection` plant with no batch. |
| **DG-6** | **Genus naming** (rule 1: SKU code must match genus) | a) `Monstera` (rename the genus row). b) `Monstera Deliciosa` (rename the 8 plants). And is `Dionaea Muscipula` a genus or a plant under another genus? | **Your call** | The genus list, SKU/genus matching, `DNM` plants. | **`Monstera Deliciosa` is the genus for `MON` (Owner).** The 8 plants change genus. Names such as `Monstera Karstenianum` do not start with the genus, so U1.1 AC8 strips nothing from them and they stay as they are. `Dionaea Muscipula` stays a genus, code `DNM` (Owner). Two plants: DNM001 is named exactly `Dionaea Muscipula`, so stripping the genus leaves an empty name and **the Owner names it `Typical`**; DNM002 becomes `GJ Bloody Nurse`. |
| **DG-7** | **`Former Batch` meaning** | a) Whole batch moved to a new number (stage change). b) Subculture child. c) Not reliable, ignore. | **c** unless you confirm a/b. Rows 92 and 100 point at themselves. | Any lineage at all; D-24 cannot use V.2 history. | **Settled by the tier (T2): no lineage is imported.** `Former Batch` goes in the batch note only. |
| **DG-8** | **Batch identity**: can one SKU + batch + stage be two physical groups? | a) Yes (PHL003 batch 003, DNM001 batch 001 look so). b) No, they are typos. | **a** until shown otherwise | The repeat-run key (AC13). | **Settled by the grain:** one batch = SKU + batch + stage (Owner). |
| **DG-9** | **Who is `Gene`** and who records imported events | a) Gene's own account. b) The Admin for all events. | **b**, with Gene in the note | `staff` / `recorded_by` on every imported row; auto-review. | **The Admin is `staff` and `recorded_by`; `Gene` goes in the event note (Owner).** Events are auto-reviewed. |
| **DG-10** | **Is `isActive`** "this row is current" or "this batch is in use"? | a) Row is current. b) Batch in use. | **a** (6 mismatches fit it) | Which batches open or close at import. | **Moot:** `isActive` is ignored. Open or skipped is decided by the last quantity (zero = skipped, Owner). |
| **DG-11** | **Housekeeping**: three real-data CSVs untracked in a public repo | a) Move outside the repo. b) Add to `.gitignore`. c) Leave. | **a** | Nothing technical; a leak risk until done. | **Moved outside the repo to `/Users/jadedh/Documents/Claude/cucumber-v2-export/` (Owner chose; done 2026-11-18).** |

| **DG-12** | **Status, source and SKU of the 60 plants with stock** (DG-5 covered only the 15 without). All 75 have a V.2 SKU; `product_plants` has no status or source. The spec rule is that a SKU is issued at promotion and a plant loads `Collection` | a) `Collection`; V.2 SKU kept in the note; the Admin promotes later and gets **new** SKUs. b) **`Portfolio`, source own-grown, V.2 SKU kept** (needs the U0.8 owner-insert rule; genus code must match). c) By plant: you mark which were bought. | **b** for own-grown Lab stock (SKU continuity with V.2); bought plants `Collection`, source `Purchase`, unlinked | AC3, AC5, AC6, spec Q3 and Q9; whether the V.2 SKU survives. | **`Portfolio`, own-grown, V.2 SKU kept (Owner, 2026-11-18);** bought plants `Collection`, source `Purchase`, unlinked. **Bought list: none (Owner, 2026-11-18)**, so all 60 load as `Portfolio` with their V.2 SKU. |
| **DG-13** | **Hoya plants now or later.** `consolidated_hoya_list.csv` (63 plants, `HYA001`–`HYA064`, SKU + name only) is in. It holds **no counts, location, status or source**, so the ~47 stock is still unsourced | a) **Load the 63 as plants now** (names stripped of the leading "Hoya"), no batch; stock entered by staff in the app once `plants_add` is on. b) Load later with the stock. c) You add a count and location per plant first. | **a** | AC9 (Hoya), the reconciliation total, the `HYA` SKU counter. | **Load the 63 Hoya plants now, no batch (Owner, 2026-11-18);** Hoya stock entered by staff once `plants_add` is on. **All 63 `Collection`, source `unknown` (Owner, 2026-11-18/19)**, V.2 SKU kept in the note. `unknown` is an existing `PlantSource` value. |
| **DG-14** | **`HYA013` is missing** from the Hoya list (all others 001–064 present) | a) Leave the number unused; the generator ends past `HYA064`. b) It is a real plant: you give its name. | **a** | AC6, the generator `setval`. | **Leave `HYA013` unused (Owner, 2026-11-18).** |
| **DG-15** | **Rename map (spec Q4).** After DG-6 the known renames are `DNM001` → `Typical` and `DNM002` → `GJ Bloody Nurse`; no `???` in either file | a) **Q4 closed:** only those two; the importer refuses any other empty or bad name. b) You add more. | **a** | AC3 and its fixtures. | **Only `DNM001` and `DNM002` (Owner, 2026-11-18).** Spec Q4 closed; the importer refuses any other empty or bad name. |
| **DG-16** | **Batches with one V.2 row** (earliest = latest) | a) **`Intake` only**, dated by the Correction; no `Count`. b) `Intake` + `Count` for every batch. | **a** (a Count equal to the Intake adds nothing) | AC8, the event count. | **`Intake` only (Owner, 2026-11-18).** |
| **DG-17** | **Month-first dates** (Inventory rows 64, 65 typed `m/d/y`; others `d/m/y`) | a) **The importer reads `d/m/y` and takes a small fix list (row → date) from you.** b) You correct the sheet first. | **a** | AC1 date refusals. | **Importer reads `d/m/y` and takes a fix list (row → date) for rows 64, 65 (Owner, 2026-11-18).** Both rows are `PGC002` (batches 001 and 002, P0, 19 and 4 to 5 plants): `Updated Date` is typed `10/07/2026` but the sub-culture date and the "Oct Week 2" label say **7 Oct 2026**, so the fix list is row 64 → 2026-10-07, row 65 → 2026-10-07. |
| **DG-21** | **`PGC002` batches 001 and 002** (Pinguicula Ibarrae) | a) Merge, count 9. b) Merge, latest count 0. c) Merge, Intake 9 then Count 0. | n/a (Owner's request) | AC7, AC8, the batch count. | **Exception (Owner, 2026-11-18): `PGC002` batches 001 and 002 (rows 64, 65, 73, 74) merge into one batch.** Both were P0 and both fell to 0 on 12 Oct 2026 (contamination 4 and 5). The merged batch gets `Intake` 9 dated 2026-10-07, then `Count` 0 dated 2026-10-12, and **is loaded** despite ending at 0. Media: `M003` (row 64's, the earliest); `M002` (row 65's) goes in the note. This makes 81 groups; 4 other zero-stock batches stay skipped, 78 batches load. |
| **DG-18** | **Split U1.10 (spec Q1)** | a) **U1.10a** importer, dry run, report, proved on a copy; **U1.10b** production load, sign-off, sheets read-only. b) One unit. | **a** | The gate path and when production is touched. | **Split: U1.10a importer, dry run, report on a copy; U1.10b production load (Owner, 2026-11-18).** |
| **DG-19** | **Re-run after the sheets change (spec Q7)** | a) **Freeze:** the export is final; a changed row means a new dry run, and on a loaded database only a top-up of rows not yet imported. b) Always a full re-import. | **a** | AC13. | **Freeze the export; a changed row means a new dry run, a loaded database only a top-up (Owner, 2026-11-18).** |
| **DG-20** | **Load day (spec Q8)**: production is stopped for the load | a) A quiet day you choose at U1.10b G6; one stop, backup before and after. b) Overnight after the 02:00 backup. | **a** or **b**, your call | G6 and the release runbook. | **A quiet day the Owner chooses at U1.10b G6 (Owner, 2026-11-18).** |
| **DG-22** | **Source of own-grown plants** ([design Q1](../roadmap/units/u1.10a-design.md#11-owner-questions)). The app's sources are `purchase`, `gift`, `propagated`, `unknown`; a `Collection` plant needs one, so the 15 stockless plants need one too | a) **`propagated` for all 75 V.2 plants** (Hoya stay `unknown`, DG-13). b) `propagated` for the 60 stocked, `unknown` for the 15 stockless. | **a** | AC3, AC5, the plant fixtures. | **`propagated` for all 75 (Owner, 2026-11-19);** Hoya stay `unknown`. |
| **DG-23** | **The `PGC002` merged batch** ends at `Count` 0 and stays `Open`, so it shows on "empty but open" (design Q2) | a) **Leave it `Open`;** the Admin closes it in the app after the load. b) The importer closes it (a `Close` dated the import day). | **a** | AC7, AC8, the batch count in the report. | **The importer closes it (Owner, 2026-11-19, not the recommendation):** a `Close` dated the import day, after the date `Correction`s (a `Correction` needs an open batch). Option b. |
| **DG-24** | **The 14 genera missing from the database** (only `HYA`, `PHL`, `ALC` are seeded; design Q3) | a) **The importer adds them as the Admin** (`add_item`), listed in the report. b) The Admin adds them on the lists page before the run; the importer refuses a missing one. | **a** | AC3, AC15 (load-day steps). | **The importer adds them as the Admin, listed in the report (Owner, 2026-11-19).** |
| **DG-25** | **Where the mapping file lives** (renames, date fixes, merge, seed genera; holds real names; design Q4) | a) **In `cucumber-v2-export/`, outside git;** a made-up one in the tests. b) In the repo. | **a** | G2 fixtures, G4 (no real names committed). | **Outside git, in `cucumber-v2-export/` (Owner, 2026-11-19);** a made-up copy in the tests. |

**Order:** DG-1 first. DG-2 only follows c. DG-3, DG-4, DG-5 and DG-6 are needed under every option. DG-7 to DG-10 only matter if history is imported, except DG-8 (repeat-run key) and DG-10, which both affect the opening balance.

## Open questions for you (detail behind the gates)

1. **Hoya:** where is the stock of about 47 (count, location, SKU)? It is in none of the three files. If it does not exist in a sheet, U1.10a AC9 needs a hand-supplied list.
2. What does `Updated Quantity` count at each stage: vessels or plants? (U1.10a Q5.)
3. The 15 plants with no Inventory row: `Candidate`, `Collection`, or skipped? Is `Pipeline` marked anywhere?
4. **Genus:** is it `Monstera` or `Monstera Deliciosa` (code `MON`)? Is `Dionaea Muscipula` meant to be a genus?
5. What do rows with `Former Batch` mean: a transfer of the whole batch, or a subculture? Rows 92 and 100 point at their own batch number: typo or real?
6. Is the same SKU + batch + stage ever two physical groups (PHL003 batch 003, DNM001 batch 001)? This decides the repeat-run key (AC13).
7. Who is `Gene`, and is there a Cucumber account for them?
8. Is `isActive` "this row is current" or "this batch is in use"? The 6 mismatches suggest the first.
9. **Housekeeping:** the three V.2 CSVs sit untracked in the repo root of a public repo. Move them outside, or add them to `.gitignore`? I changed neither.
