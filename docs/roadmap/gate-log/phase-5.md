# Gate log — Phase 5 — Analytics & monitoring

Every failed gate and every sign-off for this phase, with notes. Add new rows at the end.
Status tables: [tracker.md](../tracker.md).

| Date | Unit / Gate | Result | Notes / sent back to | Signed by |
|---|---|---|---|---|
| 2026-12-03 | U5.1 / G0 | In progress | [Spec](../units/u5.1-spec.md) drafted; Q1–Q9 answered as recommended (D-24 resolved, split into U5.1a/b); sign-off (Q10) waiting | |
| 2026-12-03 | U5.1a, U5.1b / G0 | Passed | [Spec](../units/u5.1-spec.md) signed off; Q1–Q9 as recommended; D-24 resolved; V.2 baseline acceptance and R5 reworded (Q5) | Jade |
| 2026-12-03 | U5.1a / G1 | In progress | [Design](../units/u5.1a-design.md) drafted; Owner Q1–Q4 answered as recommended; architect review done (no CRITICAL / HIGH), folded in; Q5 accepted; Owner sign-off open | |
| 2026-12-03 | U5.1a / G1 | Passed | [Design](../units/u5.1a-design.md) signed off; Q1–Q5 as recommended; architect review folded in, no CRITICAL / HIGH | Jade |
| 2026-12-03 | U5.1a / G2 | In review | Tests written first ([contracts](../units/u5.1a-design.md#15-contracts-settled-at-g2-2026-12-03)): `batches/tests` (`test_metric_figures`, `test_metrics`, `test_metric_pages`, shared `measured.py`), the two staff matrix rows with probes and page rows, `e2e/test_metrics.py` and the Home tile in `e2e/pages.py`. Stubs in `batches/metrics.py` and `media_results.py` raise `NotImplementedError("U5.1a G3")`. Local run: 163 failed, 7855 passed; the service and figure tests all stop at a stub, the rest at a missing page or tile or a stub. Green on purpose: the bad-query 404s and no tile for an account with no role. Lint and types clean. CI run: after the push. Next: sign-off (Developer + reviewer), then G3 | Claude |
| 2026-12-03 | U5.1a / G3 | In progress | Built to the G2 tests ([§15](../units/u5.1a-design.md#15-contracts-settled-at-g2-2026-12-03), items 9–10 added). `main` (#174) merged in: PR #175 conflicted, so no CI run of the red G2 tests exists. Fixed there: two matrix rows listed twice in U0.6. The Home tile test gained `/metrics/`. Local `scripts/check.sh`: format, lint, types pass; 8048 passed, 4 failed (that tile test, since fixed and rerun); coverage 97.8 % overall, 99 % on `metrics.py`, `metrics_views.py`, `media_results.py`. CI run and sign-off open | Claude |
| 2026-12-03 | U5.1a / G2 | Passed | Red baseline: local run 163 failed at the stubs, 7855 passed. No CI run of the red tests exists: the branch conflicted with `main` (#174), then was merged and built (G3). Accepted on the local run at the Owner's instruction. | Jade |
