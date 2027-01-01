# Phase 5 — Analytics & Monitoring

**Goal:** deck section *04* and SOP §8: metrics, availability, dashboards,
reports, GPS, sensors. All metrics are calculated from events — no extra
data entry (SOP §8).

**Release gate:** [R5](README.md#phase-release-gates)

---

### U5.1 · Metrics engine
- **Size:** L · **Deps:** U1.4, U1.5, U1.6 · **Decisions:** **D-24 (decided here, at G0)**
- **Source:** SOP §8 Metrics
- **Scope:** multiplication factor per SKU per cycle; contamination rate by SKU /
  media / staff / week; media effectiveness; days in stage; stage conversion;
  weeks-to-saleable; weekly lab output.
- **Acceptance:** each formula matches a hand-calculated fixture, including
  5 jars used → 55 made in 28 days and 8 → 66 in 21 days. The V.2 baselines
  (`PHL001`, `PHL003`) are notes only: V.2 history has no subcultures (U5.1 Q5).
- **Split (U5.1 Q1):** U5.1a contamination and output (M) · U5.1b growth (M).
- **Unit files:** [spec (G0 passed)](units/u5.1-spec.md) · [U5.1a design (G1 passed)](units/u5.1a-design.md) · [U5.1b design (G1 passed)](units/u5.1b-design.md)
- **Gate focus:** G2 each formula tested against a hand-calculated fixture ·
  G4 query performance review.
- **From the U5.1a G4 review (2026-12-04), for G5:** `timing_10x.py` loads no media codes, so Metrics would be timed on empty pages: load with media, several codes, splits and contamination; time the default 12 weeks, "all time" (`?by=week&from=&to=`) and a batch list. §10's "no dates" means the default period (§15.3).
- **U5.1a follow-ups (G4 MEDIUM, logged):** "all time" and its batch lists grow with history (reviewer's synthetic data: 0.9–1.5 s at 10×, 3.0–3.7 s at 30,000 batches; add F10's cache or narrow the batch-list query first); the By plant table has no pagination (about 1 MB of HTML at 10×; Owner to agree).
- **U5.1a follow-ups (G4 LOW):** `counted_in`'s filter fills a dictionary as a side effect; no output tests for a voided or corrected session, the date range, or a Transfer into a new Lab batch; entry rows take a second query.
- **U5.1b follow-ups (G4 LOW):** a stage change dated before a batch's first Intake can give negative days (Stages, Weeks to saleable); `put_on_before` recurses once per set-apart level (a chain near 1,000 would fail); `subtrees` grows with the square of chain depth (17 ms at 10×); every growth page reads the whole history, whatever the dates (§11); the Multiplication table has no pagination (about 750 KB at 3,000 plants); the planner badly under-estimates the `sessions` rows (hash join chosen in every range tried: re-check at G5). G5 still needs `uat/timing_u5_1b.py` (§10).

### U5.2 · Availability calculation
- **Size:** S · **Deps:** U1.2, U1.4 · **Decisions:** T-2, D-06, D-23 (decided at U1.3 G0), **D-34 (decided here, at G0)**
- **Source:** SOP §8 Availability, principle 6
- **Scope:** per plant, `available_to_sell = Portfolio AND units ≥ min_saleable_qty`,
  where units = sum of `live_count` over its open, non-quarantined batches at
  stage ≥ P4 (summed because a plant can have several batches, U0.2 Q7).
  Reservations come later (D-20, U5.7).
  Never typed.
- **G0 to settle:** D-34, the one function every channel calls for "what can be sold" (see the [readiness assessment](../research/sales-integration-readiness.md) G6, G9, G20). Then: which locations count as sellable. Purchased potted plants
  enter at Lab P4 (D-15), so either filter to `Nursery` or count each location
  separately. Units are counted as decided by D-22 / D-23 at U1.3: per selling
  unit, in its count unit, at its own eligible stages.
- **Acceptance:** no input field for availability anywhere; changes as soon as the
  underlying events change.
- **Unit files:** [spec (G0 passed)](units/u5.2-spec.md) · [design (G1 passed)](units/u5.2-design.md) · [G5 verify (passed)](units/u5.2-g5-verify.md) · [G6 release (passed)](units/u5.2-g6-release.md)
- **Gate focus:** G2 truth-table test of the three conditions.
- **U5.2 follow-ups (G4 MEDIUM, logged):** the AC8 scan only looks for three names in `.py` files, so it cannot prove no other module repeats the rule (reviewers check it); the plant page's counted-batch list has no limit (synthetic: p95 217 ms and 400 KB at 500 batches, 1.06 s and 2.3 MB at 3,000; cap it if a real plant reaches a few hundred).
- **U5.2 follow-ups (G4 LOW):** for U5.7, a pack larger than the stock reads "Yes, 0" on the plant page and "No" on the list, and counts are worded in plants, not packs; the AC7 form scan reads only `*forms.py`; the relaxed paging test does not bound the number of IDs; the stage list is read twice on the plant page; batch rows are read by column position.

### U5.3 · Dashboard & charts
- **Size:** M · **Deps:** U5.1, U5.2
- **Source:** deck 04 "Dashboard & Analytics"
- **Scope:** culture stage distribution; six charts (U5.3 Q2); filters by date and
  plant, plus "Just me" (own contamination and output; no staff names).
- **Acceptance:** every chart number traceable to a metric in U5.1 (stage
  distribution is new); readable on phone and desktop (light theme only, U5.3 Q5).
- **Unit files:** [spec (G0 passed)](units/u5.3-spec.md) · [design (G1 passed)](units/u5.3-design.md)
- **Gate focus:** G5 Owner checks 3 numbers against manual counts.
- **U5.3 follow-ups (G4 LOW):** Back from a chart 1 list keeps only the plant, not the dates or "Just me"; an explicit "all dates" is lost on Back from a chart 6 list; "See the table" can carry one chart's default dates to the other tab's charts; tables have no plant filter, so with a plant chosen "See the table" shows all plants (compare against the bar's own list at G5); `now_behind` loads every matching batch to show 50; `metrics_now` and `metrics_batches` are just over 50 lines; no paging test for `/metrics/now/` or that page 2 keeps the filters. G5 needs `uat/timing_u5_3.py`: the dashboard reads three metric sets in one request (reviewer's estimate: near the 2 s limit at 10×).

### U5.4 · Report builder & export
- **Size:** L · **Deps:** U5.1
- **Source:** deck 04 "Report Builder"; deck "PDF exports"
- **Scope:** custom reports across lines, plants, media, inventory, tasks, audit
  logs; save report definitions; export PDF and CSV.
- **Acceptance:** reports respect permissions (no Zoho refs for non-Owner);
  large exports don't time out.
- **Gate focus:** G4 permission review on report queries.

### U5.5 · GPS mapping
- **Size:** S · **Deps:** U1.1
- **Source:** deck 01 / 04 "GPS"
- **Scope:** store collection GPS coordinates on plants; "Open in Maps" link.
- **Acceptance:** coordinates validated (lat −90..90, lon −180..180); link opens
  the phone's map app.
- **Gate focus:** G4 location data visible only to permitted roles.

### U5.6 · Environmental telemetry (SmartLife / Tuya)
- **Size:** M · **Deps:** U3.1 · **Decisions:** D-09, D-30, D-31
- **Source:** deck 04 "Environmental Telemetry"
- **Scope:** pull temperature, humidity, light per growth room from SmartLife (Tuya) sensors
  (Owner, 2027-01-01; was UbiBot); history and charts; out-of-range alerts to Discord.
- **Acceptance:** API failures logged and shown as "data stale", never silently
  ignored; API key stored as a secret.
- **Gate focus:** G4 security review (external API, secret) · G5 one week of live readings.
- **Unit files:** [spec (G0 passed)](units/u5.6-spec.md)

### U5.8 · One count unit for plants and vessels
- **Size:** L (estimate, confirm at G0) · **Deps:** U5.3
- **Source:** Owner feedback at U5.3 G5 (2026-12-11)
- **Scope:** count plants and vessels as one unit. Owner's rule: a plant in a
  single container is 1 plant; outside the Seeds stage, a vessel with no
  plants-per-vessel number holds 1 plant.
- **Open for G0:** does a vessel batch **with** a number (10 vessels × 5) show
  as 50 plants, given the number is an estimate? Convert stored batches or only
  relabel (the database blocks changing `count_unit`, `batch_count_unit_fixed`)?
- **Touches:** availability (only plant-counted batches are sellable today, so
  the numbers would rise), moves, subculture, metrics, dashboard.

### U5.9 · Quarantine a whole batch in place
- **Size:** M (estimate, confirm at G0) · **Deps:** none · **Decisions:** reopens part of D-02
- **Source:** Owner question, 2026-12-18 (an action on a whole batch keeping its number); first drafted 2026-12-12
- **Scope:** when every unit of a batch is quarantined, the batch itself is flagged
  quarantined and keeps its number; no child batch, no empty parent. A partial
  quarantine still splits into a child. Release works as today.
- **Open for G0:** the new event action and the database rule that today allows
  `quarantined` only on quarantine-origin batches; how contamination % counts the
  units held; whether Subculture or Transfer of a whole batch should also keep the
  number (recommended: not here); subculture from quarantine (recommended: still
  Release first).
- **Touches:** `is_quarantined`, the `batches` quarantine constraint (a migration),
  media results, the contamination log, the Quarantine page.
- **Unit files:** [spec (G0 not started)](units/u5.9-spec.md)

### U5.11 · Subculture with no units taken (cuttings)
- **Size:** S (estimate, confirm at G1) · **Deps:** none · **Decisions:** none (changes a U1.5 rule)
- **Source:** Owner request, 2026-12-19 (cut tops from a batch, plants stay, new vessels
  become a new batch)
- **Scope:** the Subculture page accepts Units taken 0: the parent keeps its count and
  the new batches start with the typed number. Contaminated units must be 0 with taken
  0. Growth leaves such sessions out of the multiplication factor.
- **Settled at G0 (2026-12-19):** the same Subculture page, no separate action;
  cuttings count as output in metrics; a 0-unit session's quantity is not correctable
  (void and re-enter).
- **Touches:** `SubcultureForm.taken`, `check_numbers` and `subculture_none_used`, the
  `event_subculture_shape` constraint (a migration), `growth.factors()`, the batch
  history line and the Correct page for such an event.
- **Unit files:** [spec (G0 passed)](units/u5.11-spec.md), [design](units/u5.11-design.md)
- **U5.11 follow-ups (G4 LOW):** on the Correct page, a quantity correction refused as `subculture_nothing_to_cut` shows under **Date**; no test for that quantity correction, or for the Void refusal on the page; the count sheet refusal has no "First: …" line; a session with 0 taken can add any number of units without showing in the multiplication factor (by design, F4); the "nothing to cut" rule is in the service only, not the database; `batches/forms.py` is 823 lines (limit 800).

### U5.10 · Retire the mg count unit
- **Size:** S (estimate, confirm at G0) · **Deps:** none (U5.8a keeps `mg` apart meanwhile)
- **Source:** Owner request, 2026-12-13
- **Scope:** stop new batches counting in `mg`. Owner's answer: existing `mg`
  lots stay as they are, counted in `mg` until used up; no conversion, no
  migration, no rewritten history (the unit stays fixed for life).
- **Open for G0:** where `mg` leaves (new-batch form, the service refusal,
  subculture child units, the `S0` rule `batch_seed_lot_unit`, the "1 g packet"
  selling unit in D-23); what a seed lot weighed rather than counted uses
  instead (`seed`, or `vessel` if too small to count); whether `CountUnit.MG`
  stays for old rows only.
- **Touches:** U1.3 count units, D-22, D-23, new-batch form, `count_words`.

### U5.7 · Reservations
- **Size:** M · **Deps:** U5.2, U5.8, U1.4 · **Decisions:** D-20, D-23, D-28, D-29, D-33 (resolved at G0, 2026-12-29)
- **Source:** D-20; [Shopify roadmap plan](../research/shopify-roadmap-plan.md) I4
- **Scope:** append-only reservation ledger counting **plants**, keyed by
  channel, order ID and plant (Zoho sales order today). Available = sellable −
  reserved. A `sale` with the same channel and order ID releases the
  reservation by itself; cancelling releases all or part with a reason. Stock
  below reserved shows 0 and marks orders short. Supervisor and Owner reserve.
- **Acceptance:** AC1–AC15 in the [spec](units/u5.7-spec.md): no customer data,
  price or note; one open reservation per (channel, order ID, plant); one sale
  per (channel, order ID, batch); the order-handling code names no platform.
- **Gate focus:** G2 property-based test: available = sellable − open
  reservations for random sequences · G5 Owner reserves and ships a real
  pre-order.
- **Unit files:** [spec (G0 signed off)](units/u5.7-spec.md), [design](units/u5.7-design.md)
- **U5.7 follow-ups (G4 MEDIUM, logged):** reserve 5, pack 5, reserve 3, then correct the first sale up to 8: 3 stay reserved until released by hand (as F1 and its test say; Owner 2026-12-30: keep it, the `sale_already_recorded` message now says to release what is left; SOP note at G6); `scripts/timing_10x.py` has no reservations, so G5 must add them (the Reservations page loads every plant ever reserved, then pages in Python).
- **U5.7 follow-ups (G4 LOW):** voiding a sale and logging it again moves it after later reservations, so it takes from them (SOP note); a seed-lot sale counts as plants once the lot leaves S0; `cucumber_flag reservations on --group` turns nothing on (needs everyone; release note); `check_release` and `release` read the order twice; reservation limits (one open per key, release no more than open) are in the services only; `batches/forms.py` (824 lines), `events/services.py` (over 800 before this unit) and `event_constraints` (63 lines) are over the limits.
- **U5.12 Reservation request note (Owner, 2027-01-01, after U5.7 release):** show a customer's special request on a reservation (big leaves, big size, one particular plant in a batch) as an optional short note on Reservations, the plant page and the Sale form. Changes Q9 ("no note"): hint "about the plant only, no customer names" (D-04).
