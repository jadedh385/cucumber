# Plant Inventory V.3 — SOP V.2

> Consolidated from [[Plant Inventory V.3 Ideas V.1]] and [[Plant Inventory V.3 Ideas V.2]].
> This is the single source of context for building **Cucumber**, SEC's standalone
> plant inventory app. Decisions behind this document are recorded in the
> [Decision Register](docs/roadmap/decisions.md) (IDs like D-07 and T-3 below).
> Nothing in this SOP is TBD. The exact database fields are finalised in roadmap
> unit U0.2 (D-05); §4 shows the agreed shape.

## 1. Purpose & Scope

**What it is:** an inventory management tool for SEC's plants. It records what
plants we hold, where they are, what stage they're at, how they multiply, and
how often they get contaminated.

| In scope | Out of scope |
|---|---|
| Plant records, SKUs, lab batches, collection counts | Prices, purchase costs, payments: these stay in **Zoho Books** |
| Event log (intake, subculture, stage change, count, loss, quarantine) | CRM / customer records |
| Lineage, multiplication, contamination, media metrics | Creating or editing vendors: **Zoho Books** owns them (Cucumber keeps a read-only copy, D-04) |
| Multi-user entry + review | Per-vessel tracking (contamination is handled by quarantine batches, D-02) |
| | Export paperwork (P3 shipment / phytosanitary): parked |

**Why V.3 exists.** The V.2 Google Sheets mixed product, purchase, vessel and
event in one row. Batch IDs restarted per SKU. Lineage wasn't recorded. Outdoor
stock at the old "Land" site (now the **Nursery** location: about 47 Hoya,
roughly 22,400 THB spent) had no tracking at all. And the data went from paper
to a LINE photo to manual retyping, which introduced errors.

## 2. Fixed Principles

1. **App, not spreadsheet.** Cucumber is a standalone web app (D-01). No Google
   Forms or Sheets stage in between.
2. **No money in the app.** Costs live in Zoho Books. The app only stores the
   reference that links the two (§6, SOP-8).
3. **A plant record is not an SKU.** Every cultivar we hold gets a `PLT` record.
   An SKU is assigned only when the plant is promoted to Portfolio.
4. **Batch is the tracking unit**, not the vessel. Lineage comes from `parent_batch_id`.
5. **Events are append-only. Nothing is hard-deleted.** Counts and stages are
   calculated from events. A mistake is fixed with a **Void** (entered in error)
   or a **Correction**, always with a reason (D-07).
6. **Portfolio = intent, availability = calculated.** Nobody types "available".
7. **Enter once, in the app.** Coded fields use dropdowns, and the date and
   week are filled in automatically. The date can be moved back up to 7 days
   for work logged late, never forward.
8. **Online only.** Every site has Wi-Fi; staff phone hotspots are the backup.
   There is no offline entry (D-17).
9. **English first, Thai-ready.** All screen text is translatable so Thai can be
   added later (D-16).

## 3. Codes & Vocabulary

**IDs** (global, sequential, never reused or restarted)

| Entity | Format | Example |
|---|---|---|
| Plant | `PLT-nnnn` | `PLT-0042` |
| SKU | `<GENUS3><nnn>` (from the 1 000th in a genus: 4 digits, `PHL1000`; issued SKUs never change) | `HYA001`, `PHL003`, `ALC015` |
| Batch | `BAT-nnnnn` (shown as `<SKU or PLT> · Bnnn`) | `BAT-00117` → `PHL001 · B003` |
| Event | `EVT-nnnnn` | `EVT-01502` |
| Variant SKU | `<SKU>-<suffix>`: a plain number is plants per selling unit, `V` is one vessel | `PHL001-1`, `PHL001-5`, `PHL001-V` |

A variant SKU is **not an issued ID**. It is built from the plant's SKU and
the selling unit (see Counting below), so it has no sequence of its own. It is
only a label: anything linked to a selling unit (a Zoho item, a listing) is
keyed on plant ID + selling unit, so a new SKU after a genus reclassification
doesn't break the link.

**Plant status**

| Status | Meaning |
|---|---|
| `Candidate` | Wanted, not yet held. No batches, no counts (T-1; replaces V.2 "Pipeline"). |
| `Collection` | Held, not intended for sale. |
| `Portfolio` | Intended to sell, has an SKU. Can go back to Collection. |
| `Retired` | No longer held. |
| `Voided` | Never existed (record entered in error, D-07). Kept for history, hidden from lists. |

Flow: `Candidate` → `Collection` ⇄ `Portfolio` → `Retired`. A plant can also be
registered straight into `Collection`.

**Plant source:** `Purchase` | `Gift` | `Propagated` | `Unknown`. Only
`Purchase` has a Zoho link and a vendor (picked from the Zoho vendor list).
The Admin completes both when known; they are not needed to promote the plant
to Portfolio.
Gifts go straight into inventory with no cost record; who gave it goes in a
free-text source note.

**Location** (D-14)

| Location | What it covers |
|---|---|
| `Lab` | The old Lab **and** the old Nursery area (cultures and potted plants) |
| `Nursery` | The old "Land" site. "Land" is no longer a location. |

**Stages.** Owned by Cucumber (D-08). Codes can't be renamed because events
reference them. Each stage has a **sort order**, used for "stage ≥ P4"; codes
are not compared alphabetically.

| Order | Code | Stage | In use |
|:-:|---|---|---|
| 0 | `S0` | Seed (a seed lot, counted in `seed` or `vessel`) | ✅ new (U0.9 Q1) |
| 1 | `P0` | Sterilization / new species introduction | ✅ |
| 2 | `P1` | Multiplication | ✅ |
| 3 | `P2` | Growth | ✅ |
| 4 | `A1` | Acclimatization (hardening off) | ✅ new (D-06) |
| 5 | `P4` | Growth maturity: **potted plants** | ✅ (D-15) |
| — | `P3` | Transport | reserved (export) |
| — | `T1` | Digital content | reserved |
| — | `C0` | Clean | reserved |

- A seed lot in the Lab is a batch at `S0`, counted in `seed` (one by one) or `vessel`
  (too small to count), and stays `S0` for
  life. Germinated seedlings move into a new child batch, counted in plants or
  vessels; the stage they start in is decided at U1.5 G0.
- Lab batches **always** have a stage. Cultures grow through P0 → P1 → P2 → A1 →
  P4; purchased potted plants enter directly at P4 (D-15).
- Collection batches at the Nursery may leave stage blank.
- Each stage has a **default subculture interval** in days (1 to 365), used for due alerts
  (D-11). The Admin sets it on the stage in Lists; a stage with no days set raises no
  alert. A per-protocol override can be added later (roadmap U4.2).

**Media codes:** `M001`–`M004`, `G001`, `G002`, `R001`, managed as a list in the
app. A media code names a medium recipe. Each code has a recipe with numbered
versions: saving a change adds a version with a reason, and old versions stay
readable (U3.4a). Each version has an "in use from" date (today, or up to 7 days back). Workers can post comments on a medium; comments can't be edited or deleted. The medium page shows contamination % for each version, worked out from recorded events, once 5 batches are behind a figure (U3.4b). Components and units are managed lists too. Later, staff can
log prepared media lots made from a recipe (U3.5).

**Counting** (D-22, D-23; the convention from the
[Shopify decisions](docs/research/shopify-decisions.md#1-what-a-count-means-and-what-is-sold-d-22--d-23-together),
confirmed at U1.3 G0)

| Term | Meaning |
|---|---|
| **Plant** | Count unit `plant`. One individual you can pick up and separate: a rooted plantlet, a deflasked seedling, a potted plant, a cutting once taken. |
| **Vessel** | Count unit `vessel`. One container counted as a whole (flask, jar, tube, magenta box, cup, culture bag), whether its contents can be counted or not (callus, protocorms, sown seed). |
| **mg** | Count unit `mg`, **retired for new batches** (U5.10). Old lots keep it, and so do their split, transfer and quarantine children; weighed seed is now counted as `seed` or `vessel`, and the weight is not stored. |
| **Seed** | Count unit `seed`. A seed lot counted one seed at a time. A seed lot at `S0 · Seed` counts in `seed` or `vessel`; an old `mg` lot is never added to either. |
| **Batch** | **Holds** a count; it is never what gets counted. Each batch has one count unit, fixed for its whole life. The unit changes only when stock moves into a new child batch by subculture or transfer, with each side recorded in its own unit. A split always keeps the parent's unit and container type. |
| **Selling unit** | One way of selling a plant: the count unit it draws on and how many it takes, e.g. single = 1 plant, bag of 5 = 5 plants, flask = 1 vessel. Bags are made up at packing, not kept as batches. Each selling unit has its own eligible stages. |

- **Count units** are a **fixed list**: `plant`, `vessel`, `mg`, `seed`. Like event
  actions, they can't be added, renamed or deactivated, because stock sums
  depend on them.
- **Container types** are an **editable reference list**, for example
  "250 ml flask", "magenta box", "4-inch pot", "grow bag". A batch picks one;
  it describes the batch and never changes what is counted.

**Reference lists** (stages, media codes, locations, genus codes, container
types, media components and units) are edited by the Admin; Tech and Supervisor
may also **add** media codes, components and units. Items are **deactivated,
never deleted**: hidden from dropdowns, still shown on history.

## 4. Data Model

```mermaid
erDiagram
    PLANTS ||--o{ BATCHES : "held as"
    BATCHES ||--o{ BATCHES : "parent_batch_id"
    BATCHES ||--o{ EVENTS : "logged by"
    VENDORS |o--o{ PLANTS : "bought from"
```

| Table | Grain | Fields |
|---|---|---|
| `plants` | one per cultivar | `plt_id`, `genus`, `full_name`, `sku` (nullable, unique), `status`, `source`, `source_note` (nullable), `vendor_id` (nullable), `zoho_ref` (nullable), `min_saleable_qty` (nullable override), `promoted_by`, `promoted_at`, `notes` |
| `batches` | one per group of plants tracked together (a lab batch, a Nursery arrival, or a split-off group); a plant can have any number at any location | `bat_id`, `plt_id`, `parent_batch_id` (nullable), `location`, `stage` (nullable at Nursery only), `quarantined`, `status` (`Open` / `Closed` / `Voided`), `live_count`*, `created_at`, `closed_at` |
| `events` | one per action, append-only | `evt_id`, `bat_id`, `action`, `qty_in`, `qty_out`, `media_code`, `media_lot` (nullable, after U3.5), `stage_to`, `staff`, `occurred_at`, `week`*, `reason` (for Void / Correction / Loss), `voids_evt_id` (nullable), `note`, `entered_via` (`form` / `assistant`, D-21) |
| `event_reviews` | one per reviewed event, append-only | `evt_id`, `reviewed_by`, `reviewed_at`, `note` |
| `vendors` | read-only copy of Zoho Books vendors | `zoho_contact_id`, `name`, `active`, `synced_at` |

\* Calculated, never typed: `live_count` is the sum of events. `week` comes
from `occurred_at`.

**Event actions:** `Intake` · `Subculture` · `StageChange` · `Count` ·
`Contamination` · `Quarantine` · `Release` · `Transfer` · `Split` · `Close` · `Out` (sold or given
away) · `Loss` (died or damaged, not contamination; reason required) ·
`Correction` · `Void`

> Field names, types and the exact shape of `Void` and `Quarantine` events are
> finalised in U0.2 (D-05). The table above is the agreed shape, not the final schema.

## 5. Business Rules

1. An `sku` is assigned the first time a plant is promoted to `Portfolio`, and
   then never changes, is never cleared and is never reused. A `Portfolio` plant
   must have an SKU; a `Collection` or `Retired` plant keeps the one it has. The
   genus code must match `genus`. **Only exception:** if the Admin reclassifies
   the genus, the plant gets a new SKU for the new genus; the old one is kept as
   a former SKU (still searchable, never reused).
2. A Supervisor or the Admin can promote a plant (D-42); only the Admin can
   demote or retire one. Each change stamps
   `promoted_by` and `promoted_at`. Moving a `Candidate` to `Collection` happens
   when its first `Intake` is logged (SOP-1).
3. A `Candidate` plant can't have batches or events.
4. `source = Purchase` → `zoho_ref` and `vendor_id` are completed by the Admin when
   known. Until both are set the plant shows on the "Zoho link missing" list. They
   are not needed for promotion. Other sources can't have either. Vendors come
   only from the Zoho copy; they can't be created or edited in Cucumber (D-04).
5. A lab batch created from a subculture must have a `parent_batch_id`.
6. Every `Lab` batch has a stage (D-15).
7. `live_count` can never go negative. An event that would make it negative is rejected.
8. Events can't be edited or deleted. A mistake is fixed with:
   - **Void**: the event was entered in error. Reason is required (dropdown +
     optional note). The person who logged an event can **Undo** it for
     **10 minutes** after saving; Undo creates a Void.
   - **Correction**: the event happened but a value was wrong. Reason is required.
   - A real action that was done wrongly (e.g. wrong media used) stays recorded
     and is fixed forward with new events.
9. Plants and batches are never hard-deleted. A record entered in error is
   `Voided`; one that ended normally is `Retired` (plant) or `Closed` (batch).
   The only exceptions are anonymising staff personal data on request (PDPA)
   and wiping sandbox data (D-07).
10. Unreviewed events still count toward totals, but they are flagged until
    reviewed. **Nobody reviews their own events, except the Admin** (D-03); the
    Admin's own events are marked reviewed automatically. Reviews are stored
    separately, so events are never edited. Voids always go to the Admin's
    review queue; a voided event leaves the queue, and reviewing the Void
    covers both.
11. A quarantined batch keeps its count and lineage, but it is excluded from
    availability (§8).
12. An unidentified plant stays a valid record until it is identified, but
    it still gets a human-readable name; `???` names are not allowed. The
    naming standard is still being decided (D-19). `PHL005` ("Philodendron
    ???") is renamed when V.2 data is migrated.
13. Two plants can't share the same genus + name. Every plant except a
    `Voided` one holds its name, Retired included. Case, extra spaces and
    quote marks are ignored when names are compared.

## 6. Procedures

**SOP-1 · Register a plant** (Tech or above)
1. Search existing plants first (genus + name) to avoid duplicates. If the
   plant exists, use that record, even if it is `Retired` (ask the Admin to
   bring it back). The app refuses a second plant with the same name.
2. If the plant is wanted but not held yet, create it as `Candidate` and stop here.
3. Otherwise create the `PLT` record (or open the Candidate): genus, full name,
   `source`. Status becomes `Collection`.
4. If `source = Purchase`, pick the vendor from the Zoho list. If the seller
   isn't listed yet, type their name in the source note. The Admin adds the Zoho
   expense reference later (SOP-8). If `Gift`, note who gave it.
5. Create its first batch at the location where it is held, and log an `Intake`
   event with the quantity.

**SOP-2 · Promote to Portfolio** (Supervisor or Admin, at their judgement)
1. Open the plant and choose *Promote*. If the plant already has an SKU from an
   earlier promotion, it is reused; otherwise the app proposes the next SKU for
   that genus.
2. Confirm. The app saves the SKU, `promoted_by` and `promoted_at`.

**SOP-3 · Start a lab batch (P0)** (Tech or above)
1. Create a batch at location `Lab`, stage `P0`, linked to the plant. Set
   `parent_batch_id` if the material comes from an existing batch.
2. Log `Intake` with the explant count and media code (and the prepared media
   lot, if one is logged).

**SOP-4 · Subculture** (Tech or above, each session)
1. Pick the parent batch, then log a `Subculture` event (`qty_out` = units used).
   For cuttings, where the plants stay in the parent, units taken is 0.
2. The app creates the child batch or batches with `parent_batch_id`, the media
   code (optional prepared lot, D-12) and the stage, and logs `Intake` on each child.
3. Contaminated units that are **thrown away**: log a `Contamination` event (the
   units are removed from the batch).
4. Contaminated units that are **kept**: quarantine them (SOP-9).
5. Steps 1, 3 and 4 are one form in the app ("contaminated, thrown away" and
   "contaminated, kept" fields). Contaminated units are entered only there,
   never as a separate number on the subculture.

**SOP-5 · Stage change / transfer** (Tech or above)
- Use `StageChange` (for example P1 → P2, P2 → A1, A1 → P4) or `Transfer`
  (Lab → Nursery). A transfer moves the units out of one batch into the
  destination: by default a **new batch**, so plants of different ages stay
  apart, or an existing open batch of the same plant there if they are
  physically kept together.

**SOP-6 · Collection count** (Tech or above, **monthly**, T-3)
- For each Collection batch at the Nursery and in Lab, log a `Count` with the
  physical quantity. The app records the difference from the batch's total on
  the count date (so a count entered a day or two late is still right).

**SOP-7 · Review** (weekly)
- **Supervisor** reviews Tech events and corrections.
- **Admin** reviews Supervisor events and corrections, and any voids.
- Entries logged more than a day after the work are flagged "entered late";
  check the date. If a note gives an older real date, fix it with a
  `Correction` (reason "wrong date").
- Open the unreviewed-events queue, check entries against reality, then mark
  them reviewed, or add a `Correction` or `Void` with a reason. Adding a fix
  marks the original reviewed; the fix itself goes to the Admin's queue.
- A review can't be undone. If an event was marked reviewed by mistake and is
  wrong, fix it with a `Correction` or `Void`.

**SOP-8 · Link a purchase to Zoho Books** (Admin)
- When recording the expense in Zoho Books, type the plant's `PLT-` ID in the
  expense's **reference** field (T-4). Store the Zoho expense reference on the
  plant. Cost per plant is looked up in Zoho, by the Admin only.
- Weekly, clear the **"Zoho link missing"** list: for each purchased plant, set
  the vendor (create it in Zoho first if needed) and the expense reference.
- Receipts sent through **Anemone** follow the same rule: Anemone writes the
  `PLT-` ID into the reference field (D-13).

**SOP-9 · Quarantine contaminated vessels** (Tech or above)
1. Log a `Quarantine` event on the batch with the number of contaminated units
   being kept.
2. The app moves those units into a new child batch (`parent_batch_id` = the
   original), flagged `quarantined`. The healthy batch carries on as normal.
3. Keep quarantined vessels physically apart from healthy ones.
4. When the quarantined batch is clean, log `Release` (the flag is cleared).
   If it is lost, log `Contamination` for the remaining units and close the batch.

**SOP-10 · Fix a mistake** (anyone, for their own entries; reviewers for others)
- Just saved it wrong (within 10 minutes): use **Undo**.
- Event should never have existed: **Void** it, with a reason. If it was one
  action that made several records (a Subculture with child batches, a Split,
  a Transfer), the whole action is voided together. If a batch it created
  already has later events, the app lists them; void those first.
- Forgot to log something more than 7 days ago: log it today and write the real
  date in the note. A reviewer corrects the date during review.
- Event happened but a number or code is wrong: add a **Correction**, with a reason.
  Correcting a Split or Transfer quantity changes both batches together.
- Plant or batch created by mistake: set it to `Voided` (Admin).
- Wrong container type picked for a batch: use **Change container** on the batch
  page and say why. Supervisor or Admin at any time; the person who saved the
  batch, within 10 minutes. Open and closed batches. The batch page lists each
  change; batches split from it keep their own container. This fixes a mistake
  only; it does not record repotting.
- Batch closed by mistake: **Undo** within 10 minutes, or ask a reviewer to
  **Void** the Close. The batch reopens.

**SOP-11 · Record a loss** (Tech or above)
- Units that died or were damaged for a reason **other than contamination**
  (failed hardening off, pests, rot, breakage): log `Loss` with the number of
  units and a reason. Don't use `Contamination` for these, so the contamination
  rate stays accurate.

**SOP-12 · Split a batch** (Tech or above)
- To treat part of a batch differently (a customer pre-order, a different
  protocol, multiplication vs growing on), log `Split` with the number of
  units and a note saying why. The app moves them into a new child batch at
  the same location and stage; the rest stays in the original.

**SOP-13 · Close a batch** (Tech or above)
- A batch can only be closed when its count is 0. When an event brings a
  batch to 0, the app asks "Close this batch?"; confirm if the group is
  finished. Batches left open at 0 appear on the Supervisor's "empty but
  open" list. A closed batch never takes new stock; to fix a wrong close,
  see SOP-10.

**SOP-14 · Reserve and pack an order** (reserve: Supervisor or Admin; pack: Tech or above)
- Zoho Books holds the order, the customer and the price. Cucumber keeps only
  the sales channel, order ID and number of plants (D-04, D-29).
1. On the plant page choose **Reserve**. Those plants stop counting as available.
   There is one open reservation per channel, order ID and plant.
2. Pack the order by logging a `Sale` on the batch with the **same channel and
   order ID**. The reservation is released by itself. One order may take from
   several batches, but only one sale per channel, order ID and batch.
3. Order cancelled or reduced: **Release** on the Reservations page, with a
   reason (Supervisor or Admin).
4. Stock below what is reserved shows 0 available and marks the newest orders
   **short**. Call the customer before packing day.
5. After correcting or voiding a sale, check the Reservations page. A correction
   can leave plants reserved: release them by hand. A sale that is voided and
   logged again counts after later reservations of the same order.

## 7. Roles (D-03)

| Role | Who | Summary |
|---|---|---|
| **Admin** | Owner (Jade) | Everything; reviews Supervisor work |
| **Supervisor** | Senior staff | Logs events; reviews and corrects others' events, **not their own** |
| **Tech** | Staff (Gene, future hires) | Logs events |
| **Read Only** | Viewers | Dashboards only |

| Action | Admin | Supervisor | Tech | Read Only |
|---|:-:|:-:|:-:|:-:|
| Register plant, create batch, log events | ✅ | ✅ | ✅ | — |
| Undo own event (10 min) | ✅ | ✅ | ✅ | — |
| Reserve and release plants for an order (SOP-14) | ✅ | ✅ | — | — |
| Change any batch's container type, any time | ✅ | ✅ | — | — |
| Change the container of a batch they saved, within 10 minutes | ✅ | ✅ | ✅ | — |
| Review / correct / void others' events | ✅ | ✅ (not own) | — | — |
| Promote a plant to the Portfolio, assign its SKU (D-42) | ✅ | ✅ | — | — |
| Demote / retire / bring back / void a plant | ✅ | — | — | — |
| Edit reference lists (stages, media, locations), switch items off | ✅ | — | — | — |
| Edit media recipes, set "in use from", post media comments; add media codes, components, units | ✅ | ✅ | ✅ | — |
| View media recipes | ✅ | ✅ | ✅ | ✅ |
| See Zoho references | ✅ | — | — | — |
| View dashboards | ✅ | ✅ | ✅ | ✅ |

## 8. Calculated Outputs

**Availability**
```
available_to_sell (per plant) = status = Portfolio
                AND units >= min_saleable_qty
units             = sum of live_count over the plant's open batches that are
                    not quarantined AND at stage sort order >= P4     -- Q7
min_saleable_qty  = plant's own value if set, else the global default   -- T-2
units available   = max(0, units - open reserved plants)                -- U5.7
```

**Subculture due:** an open Lab batch (not quarantined, not empty) is due when the days
since its units got their medium (its last Subculture, else its first event) reach
its stage's default interval (D-11). It is due on day N and overdue from day N + 1.
The list is at **Subculture due** on Home (Tech and above) and `/batches/due/`;
a subculture, or a stage change to a stage with other days, clears or moves it at once (U2.2).

**Metrics** (all come from events + lineage, so no extra data entry):
- Multiplication factor per SKU per cycle
- Contamination rate by SKU / media / staff / week (including quarantined units).
  Counts `Quarantine` events plus `Contamination` on batches not under
  quarantine, so no unit is counted twice. Media, staff and week come from the
  batch's own `Intake`. `Loss` is not contamination.
- Media effectiveness by media code
- Acclimatization survival rate (A1 → P4), with losses by reason
- Days in stage, stage conversion, weeks-to-saleable
- Weekly lab output

## 9. Migration from V.2

| Item | Rule |
|---|---|
| History | **Start clean** (T-5). Each batch starts with an opening-balance `Intake` at today's count. V.2 sheets are kept read-only for reference. |
| V.2 baselines | Kept as notes: `PHL001` went 5 → 55 in ~4 weeks, `PHL003` went 8 → 66 in ~3 weeks. |
| `Pipeline` status | Becomes `Candidate` (T-1). |
| Locations | Old Lab + old Nursery → `Lab`; old Land → `Nursery` (D-14). |
| Stages | Existing P0 / P1 / P2 unchanged; potted plants → `P4`. |

**Migration prerequisite:** replace the `product_plants` tab with a filter on
`product_pipeline`. All other V.2 sheet cleanup is done.

## 10. Sources

- V.2 Google Sheets: Product Acquisition, Product Plants, Plant Inventory V.2 (data to migrate)
- [Decision Register](docs/roadmap/decisions.md) and [ADR-0001 stack selection](docs/roadmap/adr/0001-stack-selection.md)
- [[Zoho Books Automation Plan V.1]]: cost side
- [[Plants Development August 2026]]: export EPICs that will need P3/T1 later
- [[Protocol Tracking System Plan V.1]]: **shelved** (D-08); not a dependency

## Change log

| Version | Date | Changes |
|---|---|---|
| V.1 | — | First consolidated SOP |
| V.2 | 2026-10-10 | Standalone **Cucumber** app (D-01); four roles (D-03); Void / Correction / Undo, no hard deletes (D-07); locations Lab / Nursery (D-14); new stage `A1`, potted = `P4`, stage sort order (D-06, D-15); Protocol plan shelved (D-08); quarantine-by-split (D-02); Zoho vendor copy (D-04); `Candidate` status (T-1); global + per-SKU `min_saleable_qty` (T-2); monthly counts (T-3); Zoho reference text (T-4); clean start (T-5); per-stage subculture intervals (D-11); optional media lot (D-12); online only (D-17); translation-ready (D-16). All §9 TBDs closed. |
| V.2 (amended) | 2027-01-01 | Reservations: plants held for an order by channel and order ID; a matching sale releases them; available = stock minus reserved (U5.7). §7, §8, SOP-14. |
| V.2 (amended) | 2026-12-29 | A subculture may take 0 units: cuttings, where the plants stay in the parent and only the new batches are recorded (U5.11). SOP-4. |
| V.2 (amended) | 2026-12-09 | A bought plant joins the Portfolio without a vendor or Zoho reference; the "Zoho link missing" list stays (D-43, U1.12). §3, §5 rule 4. |
| V.2 (amended) | 2026-12-24 | Subculture due alerts: the Admin sets days between subcultures per stage; due list and Home tile for Tech and above, list for Read-only (U2.2). §3, §8. |
| V.2 (amended) | 2026-12-17 | `mg` retired for new batches: Start no longer offers it and refuses it; old lots and their children keep it; weighed seed is counted as `seed` or `vessel`; the 1 g packet selling unit and `W<mg>` SKU suffix are withdrawn (U5.10, D-22, D-23). §3. |
| V.2 (amended) | 2026-12-03 | A wrongly picked container type can be corrected on the batch page, with a reason: Supervisor and Admin any time, the person who saved the batch within 10 minutes (U1.11). SOP-10, §7. |
| V.2 (amended) | 2026-12-02 | Recipe versions carry an "in use from" date (up to 7 days back); Tech, Supervisor and Admin post append-only comments on a medium; contamination % per version on the medium page, shown from 5 batches (U3.4b). §3, §7. |
| V.2 (amended) | 2026-11-27 | Media recipes with numbered versions; Tech, Supervisor and Admin edit them and add media codes, components and units; switching off stays Admin only (D-35 to D-39, U3.4a). §3, §7. |
| V.2 (amended) | 2026-10-25 | New stage `S0 · Seed` (sort order before `P0`) for a seed lot in the Lab, counted in `mg`; reference lists are changed by the Admin only, a switch-off needs a reason (U0.9 Q1–Q3, Q5). §3. |
| V.2 (amended) | 2026-10-23 | IDs: an SKU grows to 4 digits from the 1 000th in a genus (`PHL1000`), earlier SKUs unchanged; `PLT-` numbers already in use are kept at the V.2 import (U0.8 Q1, Q2). §3. |
| V.2 (amended) | 2026-10-23 | Counting vocabulary: count units `plant` / `vessel` / `mg` (fixed list; `seed` added at U1.3 G0), a batch holds a count in one unit for life, selling units; container types as an editable reference list; variant SKU `<SKU>-<suffix>`, a label built from SKU + selling unit, not an issued ID (D-22, D-23 as proposed in the Shopify decisions, confirmed at U1.3 G0). §3. |
| V.2 (amended) | 2026-10-11 | One action is voided as a whole; refused while a batch it created has later events; Split / Transfer quantity corrections change both batches (U0.2 Q8). SOP-10. |
| V.2 (amended) | 2026-10-10 | Closing a batch is a `Close` event; a wrong close is voided to reopen; one-standing-batch rule removed (any number of batches per plant per location); new `Split` action; transfers go to a new batch by default; availability sums a plant's batches; pre-orders parked as D-20 (U0.2 Q7). §4, SOP-5, SOP-10, SOP-12, SOP-13, §8. |
| V.2 (amended) | 2026-10-10 | Duplicate plant names blocked by any non-voided plant, Retired included; case, spaces and quotes ignored; no `???` names; naming standard parked as D-19 (U0.2 Q6). §5 rules 12–13, SOP-1. |
| V.2 (amended) | 2026-10-10 | Event date can be moved back up to 7 days; older dates fixed by a reviewer's Correction; late entries flagged; counts compared as of their own date (U0.2 Q5). Principle 7, SOP-6, SOP-7, SOP-10. |
| V.2 (amended) | 2026-10-10 | `qty_contaminated` dropped (contamination recorded once, as events); new `Loss` action and SOP-11; contamination-rate counting rules (U0.2 Q4). §4, SOP-4, SOP-11, §8. |
| V.2 (amended) | 2026-10-10 | Reviews stored in their own append-only table; Admin's own events auto-reviewed; voided events leave the queue (U0.2 Q3). §4, §5 rule 10, SOP-7. |
| V.2 (amended) | 2026-10-10 | Zoho link for purchases can be completed after registration; required before Portfolio; "Zoho link missing" list (U0.2 Q2). §3, §5 rule 4, SOP-1, SOP-8. |
| V.2 (amended) | 2026-10-10 | Static SKU: assigned on first promotion, never changed or reused; new SKU only on genus reclassification, old one kept as former SKU (U0.2 Q1). §5 rule 1, SOP-2. |
