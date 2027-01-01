# Phase 3 — Media, Materials & Locations

**Goal:** deck section *02*: formulations, prepared media, chemical lots,
suppliers, storage locations. Prices stay in Zoho Books (SOP principle 2).

**Release gate:** [R3](README.md#phase-release-gates)

---

### U3.1 · Storage location hierarchy
- **Size:** M · **Deps:** U0.9, U1.3
- **Source:** deck 02 "Storage Locations"
- **Scope:** Site (Lab / Nursery) → room or area → shelf / chamber / bench / cold
  storage. Batches and material lots can point to a location; searchable.
  The old-Nursery area becomes a named area inside Lab (D-14).
- **Acceptance:** existing Lab / Nursery values become top-level sites;
  moving a batch is a `Transfer` event.
- **Gate focus:** G1 migration of existing location values.
- **Unit files:** [spec (G0 draft)](units/u3.1-spec.md)

### U3.2 · Supplier & contact directory
- **Size:** S · **Deps:** U0.6 · **Decisions:** D-04
- **Source:** deck 02 "Supplier Contacts"; SOP §1 (no CRM)
- **Scope:** read-only, one-way copy of the **Zoho Books vendor list** (D-04),
  keyed by Zoho contact ID. Staff pick vendors; nobody creates or edits them in
  Cucumber. No customers.
- **Acceptance:** no price or payment fields exist; no create/edit screens for
  vendors; a vendor renamed in Zoho shows the new name after the next sync.
- **Replaceable accounting tool (Owner, 2026-12-30):** Zoho Books may be replaced; losing the data copied or pushed is acceptable. Keep everything Zoho-specific in one module and use neutral names for stored fields, permissions and page words (for example "accounting ID", not `zoho_contact_id`), so a switch replaces that module. Includes renaming the existing `vendors.zoho_contact_id` key (migration).
- **Gate focus:** G4 personal data stored only as decided; Zoho API token kept
  out of the code.

### U1.9 · Zoho Books reference link (moved from Phase 1)
- **Size:** S · **Deps:** U1.1, U3.2 · **Decisions:** T-4
- **Source:** SOP-8, rule 3, principle 2
- **Scope:** store `zoho_ref` on plants with `source = Purchase`; Owner-only visibility.
  **No amounts stored.**
- **Acceptance:** Purchase without vendor or `zoho_ref` is accepted and listed on
  "Zoho link missing"; promotion to Portfolio no longer waits for them (U1.12)
  (U0.2 Q2); non-Owner never sees `zoho_ref` in UI or API.
- **From U1.2 G0 (2026-11-06):** linking a vendor and Zoho reference to a plant whose source is not `Purchase` switches it to `Purchase` in the same step. U1.12 dropped the database rule that refused a `Portfolio` Purchase plant without both, so this is no longer forced; U1.9 settles it at its G0. Plants marked `Unknown` or `Gift` can be promoted in U1.2 with no link.
- **G0 to settle:** convention when one Zoho expense covers several plants
  (several `PLT-` IDs in the reference field, or one per line item).
- **Gate focus:** G4 security review on field-level permission.
- **Unit files:** [spec (G0 draft)](units/u1.9-spec.md)
- **Moved 2026-11-18 (Jade):** not needed for R1; build with U3.2 so vendors come from the real sync, not a CSV. Spec draft with 17 ACs kept in [u1.9-spec.md](units/u1.9-spec.md).

### U3.3 · Materials & chemical lots
- **Size:** L · **Deps:** U3.1, U3.2
- **Source:** deck 02 "Materials & Inventory"
- **Scope:** materials catalogue; lots (lot no., supplier, received, expiry,
  quantity, location); lot usage history; expiry status.
- **Acceptance:** expired lots flagged and blocked from new media prep; usage
  can't exceed stock; no cost fields.
- **Gate focus:** G2 expiry and stock-guard tests.

### U3.4a · Media formulation: recipes and versions
- **Size:** M · **Deps:** U0.6, U0.7, U0.9 · **Decisions:** D-35, D-36, D-37, D-38, D-39
- **Source:** deck 02 "Media Formulations" (tier 1)
- **Scope:** each media code gets a recipe: a list of components, each with an amount
  and unit; base medium; optional target pH; a free note. Editing writes a new numbered
  version; old versions stay readable and can be compared. Tech, Supervisor and Admin edit
  recipes and add components and units (lists start empty); Admin alone switches
  codes off. No starting data is loaded.
- **Acceptance:** no existing code, label or on/off state changes; every change is audited.
- **Gate focus:** G2 version and permission tests (Read only refused).
- **Unit files:** [spec (G0 signed off 2026-11-23)](units/u3.4-spec.md)

### U3.4b · Media formulation: comments and results
- **Size:** M · **Deps:** U3.4a · **Decisions:** D-40, D-41; D-24 (U5.1) for multiplication
- **Scope:** an "in use from" date on every version (AC19; a code's first version takes
  its save date). Append-only comments on a medium, tied to the version current when posted.
  Contamination % per recipe version over its life, shown only from 5 batches, with stage
  as a filter. Multiplication waits for U5.1.
- **Gate focus:** G2 append-only tests; every figure traceable to its batches.
- **Unit files:** [spec (G0 signed off 2026-11-23)](units/u3.4-spec.md) · [design (G1)](units/u3.4b-design.md)

### U3.5 · Media batch preparation
- **Size:** L · **Deps:** U3.3, U3.4a, U1.4 · **Decisions:** D-12
- **Source:** deck 02 "batch preparation logs" (tier 2)
- **Scope:** prep log from a template: volume, lots consumed, measured pH, date,
  staff. Creates a prepared-media lot that subculture events can reference.
- **Acceptance:** lot consumption deducted atomically; pH outside range needs a note;
  traceability from any plant batch → media lot → chemical lots.
- **Gate focus:** G2 end-to-end traceability test.

### U3.6 · Push plant and selling-unit items to Zoho Books
- **Size:** M, to confirm at G0 · **Deps:** U3.2, U1.9, U5.2 · **Decisions:** D-30, D-31, D-33
- **Source:** [U5.7 spec](units/u5.7-spec.md) Q2 (2026-12-25): Zoho Books owns the selling price, so every plant and selling unit someone can order needs a Zoho item. Today items are made by hand.
- **Scope:** create and update the Zoho Books **item** for a plant and selling unit (D-23: linked by plant ID + selling unit, not SKU text), through the same Zoho connection and job runner as the vendor copy (U3.2). Cucumber never writes or reads a price.
- **G0 to settle:**
  1. **Which item fields Cucumber owns** (proposal: name, SKU label, unit, active flag) and which stay Zoho-only (price, tax, account, stock tracking). A field Cucumber owns is overwritten on each push; staff edits in Zoho are lost.
  2. **How existing items are matched** before the first push: by SKU label, by hand-made list, or by a one-off review screen, so no duplicate item is created. Where the match is stored (`zoho_ref` is for purchases and is Owner-only).
  3. **When a push happens:** on plant or selling-unit change, on request, or in a nightly job; and what staff see when Zoho refuses.
  4. **Renames and withdrawn items:** an item is made inactive, never deleted (principle 2, items already used on Zoho orders).
- **Acceptance (draft):** no price field exists in Cucumber; an item is never created twice for the same plant and selling unit; a failed push is shown and retried, not lost; the Zoho token stays out of the code.
- **Replaceable accounting tool (Owner, 2026-12-30):** Zoho Books may be replaced; losing the data copied or pushed is acceptable. Keep everything Zoho-specific in one module and use neutral names for stored fields, permissions and page words (for example "accounting ID", not `zoho_contact_id`), so a switch replaces that module. Uses the same module and names as U3.2.
- **Gate focus:** G1 the matching rule; G4 Zoho token and write scope.
- **Not blocking U5.7:** reservations need only (channel, order ID).

