# R0 · Platform ready: what is left

Draft 2026-12-07, not committed. Criteria: [README](README.md#phase-release-gates).

## Criteria

| Criterion | State | Evidence |
|---|---|---|
| Phase-0 decisions Resolved | ✅ | Every decision that blocks a U0.x unit is Resolved (D-01, 02, 03, 05, 06, 07, 10, 14, 15, 16, 17, 25, 26). D-30 is Open and blocks only U2.8, U3.2, U5.6 ([decisions.md](decisions.md), row D-30) |
| CI fails below 80 % coverage | ✅ (as the Owner defined it) | `pyproject.toml:92` `fail_under = 80`, applied by `pyproject.toml:82` `--cov`; run by `scripts/check.sh` (pytest line) from `.github/workflows/ci.yml:139-140`. "Blocks merges" is by convention: [u0.3-spec Q1](units/u0.3-spec.md) chose to stay on the free plan, and GitHub still answers 403 on branch protection (checked 2026-12-07). Owner: confirm that reading of R0 |
| Staging + production deployed | ✅ per the gate log | Production `2026.12.4`, staging rehearsed 12-06 ([phase-5 log](gate-log/phase-5.md)). Not seen live |
| Restore drill passed | ✅ | U0.11 G5/G6: 84 s against 4 h ([gate log](gate-log/phase-0.md), 11-06 and 11-12) |
| Permission matrix tested for all 4 roles | ✅ | `cucumber/accounts/tests/test_matrix.py:81-141` (spec rows typed in by hand; every cell for the 4 roles + no role), `test_matrix_services.py:86-89, 314-315` (each role × each service row), `test_matrix_pages.py:229-231` (get/post × 4 roles + none × every guarded route) |

## Tracker cells still `·`

| Cell | Verdict | What closes it |
|---|---|---|
| U0.4b G2 | Claimed, not proven | Log says "tests first for `check_dns.py` and the hardening". Tests and code are in one commit each (`7f8d0c0`, `a80e781`); no CI run shows them red. Owner decides: accept the log's word and record "recorded late" as U0.1 G2/G3 was, or leave `·` |
| U0.4b G3 | CI half proven | Merged PRs #23, #30, #33, #34 all had Lint/types/tests, Container image and title checks green (coverage gate runs inside that check). Developer sign-off and the function-size / secrets checks are not recorded |
| U0.4b G4 | **Never happened** | No review log for U0.4b code (PRs have no reviews; only the G1 architect review exists). It covers container hardening, tunnels and Access, so a security review applies. Run one, log it, then G4 |
| U0.4b G6 | Never recorded | Production copy + tunnels were done in step 6 and release `2026.10.1` is in the U0.4a G6 note, but no U0.4b row, and G4 comes first (gates.md "No skipping") |
| U0.1 G6 | Never recorded | Stack runs in production (`2026.10.1`+), like U0.2a/U0.2b/U0.3, whose G6 rows cite that release. No row for U0.1; the sign-off is the Owner's |

Note: U0.11 passed G6 on 11-12 while its dependency U0.4b is not at G6 (gates.md rule 1). Closing U0.4b fixes that too.

## D-30

Does not block R0. R0 asks for Phase-0 decisions; D-30 is a gate for U2.8, U3.2, U5.6, and U0.11 shipped on a `launchd` timer as a recorded assumption (u0.11-spec Q4, u0.11-design C4). Recommend: leave Open.

## Carry-forwards R0 needs closed

| Item | Source | R0? |
|---|---|---|
| U0.4b G4 review | above | **Yes** (U0.4b cannot reach G6 without it) |
| U0.4b G2/G3/G6 and U0.1 G6 cells | above | **Yes** (all units at G6) |
| U0.11 AC6, failure alert on staging | U0.11 G5 note §4, G6 row 11-12 | No: Owner closed it as "carry-forward, not a blocker" |
| U0.11 C5, unpruned `*-prerestore-*` copies | U0.11 G4 11-04 | No |
| U0.4b finding 2: `/` shows *Not Found* | U0.4b G5 note | No |
| U0.4b finding 1: Mac sleeps on battery | same | No (keep on charger) |
| U0.4b AC21 router pages, lab visit | same | No ("not a condition of G5") |
| U0.4b AC17 Asus SSH sign-in lapsed, refresh | same | No |
| Before R1: Ethernet adapter, router UPS, 80-100 GB free | U0.4b AC18 | No, R1 |
| U0.4a G5: `--source` re-tag finding, draft releases, staging secrets in password manager | U0.4a G5 row | Not checked: U0.4a is at G6, so presumably closed; read [u0.4a-g6-release.md](units/u0.4a-g6-release.md#results) to confirm |
| D-26 "revisit at U0.10 G0" | decisions.md | Not found in the U0.10 spec or log; Owner to say if it was revisited |

## Waiting for the Owner

Claude cannot reach the production Mac or the E2E Access token.

- [ ] Say how to record U0.4b G2 and G3 (the question the 10-19 row left open).
- [ ] Confirm "CI blocks merges" means AC4 plus the merge-with-Claude rule.
- [ ] Sign off U0.1 G6 and U0.4b G6 once G4 is done.
- [ ] Production still on `2026.12.4`: on the production Mac run `docker ps` in the production folder and `curl -s localhost:8000/health/`, paste the output.
- [ ] Staging: same two commands on the Asus.
