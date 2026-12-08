# Phase 1 — Core Inventory (MVP)

**Goal:** implement SOP-1 to SOP-7 (SOP-8, the Zoho link, moved to Phase 3) so V.3 fully replaces the V.2 Google Sheets.
This is the MVP. Deck section: *01 Core Lab Management* (registry, lines,
subculture) — depth features follow in Phase 2.

**Release gate:** [R1](README.md#phase-release-gates)

---

### U1.1 · Plant registry (mother plant inventory)
- **Size:** M · **Deps:** U0.7, U0.8, U0.9, U0.10
- **Source:** SOP-1, SOP §3 sources; deck 01 "Mother Plant Inventory"
- **Scope:** create / view / search plants: genus, full name, source, notes.
  Duplicate check (genus + name) before create. A plant we hold starts as
  `Collection`; one we only want starts as `Candidate` (U1.1 Q2). No acquisition
  date (U1.1 Q3, Owner 2026-11-05); revisit when a need comes up.
- **Acceptance:** search shows likely duplicates before save, Retired plants
  included; `PLT-` ID assigned; unidentified plants are valid but need a
  human-readable name, no `???` (U0.2 Q6). Naming rules come from D-19.
- **Production rule (U0.8 design Q2, Owner 2026-10-23):** no plant is added
  on production until the V.2 import (U1.10b) is done, so the import can keep
  the `PLT-` numbers already in use. U1.1 can ship, with adding plants
  switched off on production by a flag until then. If the Owner decides
  there will be no import, the rule falls away.
- **From U0.10 Q2 (Owner, 2026-10-28):** the app's global search box, moved
  here from the app shell: it finds plants by genus + name, SKU, `PLT-`
  number and former SKUs. U0.10 leaves its place in the top bar.
- **Gate focus:** G2 fuzzy duplicate tests · G5 Owner registers 5 real plants.

### U1.2 · Plant status & SKU promotion
- **Size:** S · **Deps:** U1.1, U0.6 · **Decisions:** T-1
- **Source:** SOP-2, SOP §5 rules 1–2
- **Scope:** Owner-only promote / demote / retire. Promote proposes next SKU for
  the genus; stamps `promoted_by` / `promoted_at`.
- **Acceptance:** SKU only set when `Portfolio`; unique; genus prefix matches;
  non-Owner gets 403; demote keeps SKU history in audit.
- **Gate focus:** G2 rule-1 and rule-2 tests per role.
- **From U1.2 G4 (2026-11-07, Owner decided 2026-11-08):** built at G4: pasted line breaks in a note become spaces; Bring back refuses a plant with no source ("set it on the Correct page first"); the double-tap grace is 10 seconds, not 10 minutes.
  **G5** Owner UAT: paste a two-line note into Retire; retire a Collection plant, clear its source on the Correct page, then Bring back and read the refusal; tap Retire twice quickly (one history row) and from a stale tab a minute later ("changed meanwhile").
  **G6** before any production rollback of `plants 0006`, run `SELECT count(*) FROM plants WHERE status IN ('retired','voided') AND source IS NULL`; the undo refuses while it is above 0. Stop the app first (the count is a plain SELECT, no table lock).
  **Later:** a real SKU put in the hidden `previewed_sku` field still gives a wrong "taken meanwhile" line on that Admin's own page. Fix only if the page ever shows it to someone else.

### U1.3 · Batches
- **Size:** M · **Deps:** U1.1 · **Decisions:** D-02, D-14, D-15, **D-22 and D-23 (decided here, at G0)**; D-20 and D-28 settled before G0
- **Source:** SOP §4 `batches`, SOP-3
- **Scope:** batches in `Lab` (stage required) or `Nursery` (stage optional);
  any number of open batches per plant per location (U0.2 Q7). Optional
  `parent_batch_id`. `Split` moves units into a new child batch with a note
  (SOP-12). Closing is a `Close` event at count 0: the app asks when a batch
  reaches 0, and voiding the Close reopens it (SOP-13). Display
  `<SKU or PLT> · Bnnn`.
- **Acceptance:** Lab batch requires a stage; Nursery batch may omit it; split
  conserves units; a batch closes only at 0; voiding the Close reopens it;
  "empty but open" list for the Supervisor.
- **Gate focus:** G1 display-ID rule documented · G2 split, close and reopen tests.
- **From U1.2 G4 (2026-11-07):** the batch-create service must lock the plant row (`FOR NO KEY UPDATE`) and refuse unless the plant is Collection or Portfolio. Django's foreign keys are deferred, so a batch insert takes its `FOR KEY SHARE` only at commit, and Retire or Void (U1.2) can commit first. **G2** a race test: Retire or Void against a batch insert in flight, in both orders, and no batch ends up on a Retired or Voided plant. **G4** review this lock.
- **From U0.9 G1 (2026-10-26):** the `S0 · Seed` rule (U0.9 AC1, Q4 a) is built
  here, with count units: an `S0` batch never changes stage, and no batch
  changes into `S0`; seedlings move into new child batches. Decide with D-22
  whether an `S0` batch must count in `mg`, and the Owner's point that a
  countable seed lot may record a number of seeds (a fourth count unit such as
  `seed`, or an estimate beside the mg). `count_unit` uses
  `references.fixed.CountUnit`; `container_type` is a foreign key to
  `container_types`; both are checked with `check_active`
  ([U0.9 design §12b](units/u0.9-design.md#12b-carry-forwards)).

### U1.4 · Event logging & live counts
- **Size:** L · **Deps:** U1.3, U0.7 · **Decisions:** D-28
- **Source:** SOP §4 `events`, §5 rules 5–7, principle 5
- **Scope:** log `Intake`, `Count`, `Contamination`, `Out`, `Sale` (D-28), `Loss` (SOP-11), `Correction`.
  `live_count` and `week` always calculated. Unreviewed events flagged.
- **Acceptance:** event that would make `live_count < 0` is rejected with a clear
  message; events can't be edited; `Correction` adjusts totals; week derived
  from `occurred_at`.
- **Gate focus:** G2 property-based test: count = sum of events for random
  sequences · G4 DB review on the count query · G5 10× volume timing.

### U1.5 · Subculture & branching
- **Size:** M · **Deps:** U1.4
- **Source:** SOP-4, rule 4; deck 01 "Subculture & Branching"
- **Scope:** one form: pick parent, units used, number of child batches, media
  code, stage, contaminated thrown away, contaminated kept. Creates children with
  `parent_batch_id` and `Intake` on each, in **one transaction**; contamination
  and quarantine are written as separate operations (U0.2 Q4).
- **G0 to settle** (from U0.9 Q8): the stage germinated seedlings enter when
  they leave an `S0 · Seed` batch (`P0`, `P1`, `P2`, or no default so the Tech
  picks), and whether seedlings count towards the multiplication factor (D-24)
  before they are multiplied.
- **Acceptance:** all-or-nothing (a failure creates no partial children);
  contaminated units leave the parent; parent can't go negative.
- **Unit files:** [spec (G0 passed)](units/u1.5-spec.md) · [design note (G1 passed)](units/u1.5-design.md)
- **Gate focus:** G2 transaction-rollback test · G5 Staff runs a real
  subculture session with the phone.

### U1.6 · Stage change & transfer
- **Size:** M · **Deps:** U1.4
- **Source:** SOP-5
- **Scope:** `StageChange` (e.g. P1 → P2) and `Transfer` between locations;
  transfer moves units out of one batch and into the destination atomically:
  a new batch by default, or an existing open batch of the same plant (U0.2 Q7).
- **Acceptance:** reserved stages are hidden until enabled; transfer conserves
  units (out = in).
- **Unit files:** [spec (G0 passed)](units/u1.6-spec.md) · [design note (G1 passed)](units/u1.6-design.md)
- **Gate focus:** G2 conservation test.

### U1.7 · Collection counts
- **Size:** S · **Deps:** U1.4 · **Decisions:** T-3, D-15, D-17
- **Source:** SOP-6
- **Scope:** count sheet listing Collection plants' open batches, grouped by
  location (Lab, Nursery); enter physical quantity; app stores the difference
  from the last count.
- **Acceptance:** difference shown before save; overdue counts listed per the T-3 cadence.
- **Unit files:** [spec (G0 draft)](units/u1.7-spec.md)
- **Gate focus:** G5 Staff completes a full count walk at the nursery.

### U1.8 · Review queue & corrections
- **Size:** M · **Deps:** U1.4, U0.6
- **Source:** SOP-7, rule 7
- **Scope:** queue of unreviewed events **and voids** (D-07), filters by week /
  staff / batch; mark reviewed (single + bulk); add `Correction` from the queue.
- **Acceptance:** reviewed events stamp `reviewed_by` / `reviewed_at`; only Admin
  and Supervisor can review (D-03); a Supervisor's own events and corrections
  appear only in the Owner's queue and can't be reviewed by that Supervisor;
  unreviewed events still count toward totals.
- **Gate focus:** G5 Owner does a weekly review on a week of real data.
- **Unit files:** [spec (G0 draft)](units/u1.8-spec.md)
- **From U0.2b G5 (timing at 10×):** the queue with 7,000 waiting took 1.6 s, mostly
  the "dated before a count" flag. Show the queue a page at a time and work out
  flags only for the page shown ([timing note](units/u0.2b-g5-verify.md)).

### U1.9 · Zoho Books reference link — **moved to Phase 3 (2026-11-18)**
Now built with the vendor sync, see [Phase 3](phase-3-media-materials.md#u19--zoho-books-reference-link-moved-from-phase-1).
Why: the vendor list stays empty until U3.2, and neither the V.2 sheets nor Zoho hold
vendors or references for today's plants, so there is nothing to link at R1.
Until then purchased plants are accepted and listed as "Zoho link missing" but stay
`Collection` (U1.2 Q6; the database refuses a `Portfolio` purchase without both).

### U1.10a / U1.10b · V.2 data migration
- **Size:** L · **Deps:** U1.1–U1.8 · **Decisions:** T-1, T-5
- **Split (DG-18):** U1.10a is the importer, dry run and report, proved on a copy (G0–G5); U1.10b is the production load, sign-off and sheets read-only (its own G5/G6).
- **Source:** SOP §1 "Why V.3", §9 migration prerequisite, §10 sources
- **Bought plants (U1.9 moved to Phase 3):** import with source `Purchase`, no vendor, no
  Zoho reference, and status `Collection` (never `Portfolio`); they show on the
  "Zoho link missing" list until U1.9. V.2 has no vendor or reference data to carry.
- **Scope:** import Product Plants and Plant Inventory V.2 (Product Acquisition is not imported, Owner 2026-11-19);
  map statuses; rebuild batches; generate opening `Intake` events; old land and
  nursery stock (≈ 47 Hoya) included. Map V.2 locations per D-14:
  `Nursery` → `Lab`, `Land` → `Nursery`. Plants named with `???` (e.g.
  `PHL005`) are renamed under the D-19 standard before import (U0.2 Q6). A
  leading genus word is removed from each name (U1.1 AC8). Once plants are
  added on production, switch `plants_add` on, and remove the flag one release
  later (U1.1 Q6).
- **Acceptance:** reconciliation report: every V.2 row is imported, merged, or
  rejected with a reason; counts per SKU match V.2 totals.
- **Gate focus:** G2 dry-run on a copy, idempotent re-run · G5 Owner signs the
  reconciliation report · G6 V.2 sheets set read-only.
- **From U0.8 G4:** an owner insert that keeps its own id locks the table
  (`SHARE ROW EXCLUSIVE`) from inside the INSERT, so two imports at once can
  deadlock and app writes to that table wait until the import commits. Run one
  import at a time; take `LOCK TABLE plants, batches, events IN SHARE ROW
  EXCLUSIVE MODE` at the start of the import's transaction (the app's lock
  order) so it waits instead of deadlocking ([U0.8 design §16](units/u0.8-design.md#16-g4-review-2026-10-24)).

---

### U1.11 · Correct a batch's container
- **Size:** S · **Deps:** U1.3, U0.7, U0.9 · **Status:** G0–G6 passed by 2026-12-08 ([design](units/u1.11-design.md), [G5](units/u1.11-g5-verify.md), [G6](units/u1.11-g6-release.md))
- **Source:** Owner, 2026-11-26: a batch was created with the wrong container and had history before it was seen
- **Scope:** change a batch's container type to fix a mistake, keeping its entries; record old, new,
  who, when and why. Supervisor, Admin, and the worker who created it within 10 minutes;
  required free-text reason. Real repotting is out of scope.
- **Acceptance:** AC1–AC9 in the [spec](units/u1.11-spec.md); Q4–Q8 answered.
- **Gate focus:** G2 permission and 10-minute tests, audit row with a note and no reason code.

### U1.12 · Bought plants join the Portfolio without a Zoho link
- **Size:** S · **Deps:** U1.2 · **Decisions:** D-43
- **Source:** Owner, 2026-12-08; amends SOP §5 rule 4
- **Scope:** remove the promotion block in the service and the database; the fields, the
  "only bought plants have them" rule, the list and U1.9 stay.
- **Acceptance:** AC1–AC8 in the [spec](units/u1.12-spec.md).
- **Gate focus:** G1 rollback · G2 old refusal tests turned round · G6 SOP amended.
