# Gate log — Phase 2 — Lab depth

Every failed gate and every sign-off for this phase, with notes. Add new rows at the end.
Status tables: [tracker.md](../tracker.md).

| Date | Unit / Gate | Result | Notes / sent back to | Signed by |
|---|---|---|---|---|
| 2026-12-15 | U2.1 / G0 | In progress | [Spec](../units/u2.1-spec.md) drafted from the code: a "line" is already one Intake batch and its descendants (U5.1b). Open: Owner answers Q1–Q6 | Claude |
| 2026-12-15 | U2.1 / G0 | Passed, signed off by the Owner (2026-12-15) | [Spec](../units/u2.1-spec.md): Q1–Q6 as recommended (a line is one Intake batch and its descendants; new page per line; links only; no new permission; contamination log without a %; one M unit before U2.2) | Jade |
| 2026-12-15 | U2.1 / G1 | In progress | [Design](../units/u2.1-design.md) drafted: no migration, no new permission; `read_family(plant_id)` reads one plant (a child is always its parent's plant), stage dates from U5.1b's `subtrees`, batch history row builder shared with the timeline. Architect review done (1 HIGH: contamination totals defined as Thrown away and Quarantined, never added; 11 others folded in). Open: Owner answers Q1–Q5 | Claude |
| 2026-12-15 | U2.1 / G1 | Passed, signed off by the Owner (2026-12-15) | [Design](../units/u2.1-design.md): Q1–Q5 as recommended (timeline 100 a page oldest first with Latest; same rows as the batch history; plant Lines table shows furthest stage; imported lines shown with a note; Thrown away and Quarantined kept apart) | Jade |
| 2026-12-15 | U2.1 / G2 | In progress | Tests written first (see [design §15](../units/u2.1-design.md#15-contracts-settled-at-g2-2026-12-15)): service, page, family-read, history-split and phone tests; stubs raise `NotImplementedError("U2.1 G3")`. The new tests are meant to fail, each at a stub or a missing page; the two that pass today pin the batch history's text and the unchanged `read_family()`. Open: Owner sign-off on the contracts | Claude |
| 2026-12-15 | U2.1 / G3 | In progress | Built to the G2 tests: `batches/line.py`, `line_pages.py`, `line_views.py`, the line page, the batch page link and the plant page Lines table. Full suite 8590 pass; only the phone e2e (needs the local live server) not run. Seven G2 test fixes and the AC12 count (13 + 1 + 7 = 21) are in [design §16](../units/u2.1-design.md). Open: G2 contract sign-off, code review, phone e2e | Claude |
| 2026-12-16 | U2.1 / G2 | Passed, signed off by the Owner (2026-12-16) | [Design §15](../units/u2.1-design.md#15-contracts-settled-at-g2-2026-12-15) contracts accepted as written | Jade |
| 2026-12-16 | U2.1 / G3 | Passed, signed off by the Owner (2026-12-16) | Built to the G2 tests; CI green on PR #227 (merged to main as 07abec3). Phone e2e (`e2e/test_line.py`, AC13, 375 px, local live server) run 2026-12-16: 1 passed | Jade |
