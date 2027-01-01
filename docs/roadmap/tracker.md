# Unit × Gate Tracker

Mark each cell with the sign-off date (e.g. `10-14`) when the gate passes.
`·` = not started · `▶` = in progress · `✗` = failed (see gate log) · `—` = Won't Do.

**Gates:** G0 Spec · G1 Design · G2 Tests First · G3 Build · G4 Review · G5 Verify · G6 Release — see [gates.md](gates.md).

## Phase 0 — Foundations

| Unit | Name | Size | Blocked by | G0 | G1 | G2 | G3 | G4 | G5 | G6 |
|---|---|:-:|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| U0.1 | Decisions & stack | M | D-01, D-10, D-17 | 10-11 | 10-11 | 10-11 | 10-11 | 10-11 | 10-19 | · |
| U0.2a | Domain model: schema | M | D-02, D-05, D-07, D-15; U0.3 | 10-11 | 10-11 | 10-12 | 10-12 | 10-12 | 10-12 | 10-19 |
| U0.2b | Domain model: event core services | M | U0.2a | 10-11 | 10-11 | 10-12 | 10-12 | 10-12 | 10-12 | 10-19 |
| U0.3 | Repo, CI, test harness | M | | 10-11 | 10-11 | 10-12 | 10-12 | 10-12 | 10-19 | 10-19 |
| U0.4a | Environments: app packaging & deploy | M | D-10, D-25, D-26; U0.3 | 10-13 | 10-13 | 10-13 | 10-13 | 10-13 | 10-16 | 10-19 |
| U0.4b | Environments: hosts, Cloudflare & go-live | M | D-10, D-25, D-26; U0.4a | 10-13 | 10-16 | · | · | · | 10-19 | · |
| U0.5 | Authentication | M | U0.3, U0.4a | 10-19 | 10-19 | 10-19 | 10-19 | 10-19 | 10-19 | 10-19 |
| U0.6 | Roles & permissions | M | U0.5 | 10-19 | 10-19 | 10-19 | 10-20 | 10-20 | 10-20 | 10-20 |
| U0.7 | Audit trail & append-only store | M | U0.6 | 10-20 | 10-20 | 10-20 | 10-20 | 10-21 | 10-22 | 10-22 |
| U0.8 | ID sequence service | S | U0.2a | 10-23 | 10-23 | 10-24 | 10-24 | 10-24 | 10-24 | 10-24 |
| U0.9 | Reference lists | S | U0.6, U0.7 | 10-25 | 10-26 | 10-26 | 10-27 | 10-27 | 10-27 | 10-28 |
| U0.10a | App shell: shell & kit | M | U0.5 | 10-28 | 10-28 | 10-29 | 10-29 | 10-30 | 10-31 | 11-01 |
| U0.10b | App shell: list pages | S | U0.10a, U0.9 | 10-28 | 11-02 | 11-02 | 11-02 | 11-02 | 11-03 | 11-03 |
| U0.11 | Backup & restore baseline | S | U0.4b | 11-04 | 11-04 | 11-04 | 11-04 | 11-04 | 11-06 | 11-12 |
| **R0** | **Platform ready** | | | | | | | | | · |

Gate log: [Phase 0](gate-log/phase-0.md)

## Phase 1 — Core inventory (MVP)

| Unit | Name | Size | Blocked by | G0 | G1 | G2 | G3 | G4 | G5 | G6 |
|---|---|:-:|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| U1.1 | Plant registry | M | | 11-05 | 11-06 | 11-06 | 11-06 | 11-06 | 11-06 | 11-06 |
| U1.2 | Status & SKU promotion | S | T-1 | 11-06 | 11-06 | 11-07 | 11-07 | 11-08 | 11-08 | 11-08 |
| U1.3 | Batches | M | D-02, D-15, D-20, D-22, D-23, D-28 | 11-08 | 11-08 | 11-09 | 11-09 | 11-09 | 11-11 | 11-11 |
| U1.4a | Events: log pages, sale, live count | M | D-28 | 11-11 | 11-12 | 11-12 | 11-12 | 11-12 | 11-13 | 11-13 |
| U1.4b | Events: Void, Correct, Done by | M | U1.4a | 11-11 | 11-13 | 11-13 | 11-13 | 11-14 | 11-15 | 11-15 |
| U1.5 | Subculture & branching | M | U1.4a | 11-15 | 11-15 | 11-15 | 11-15 | 11-15 | 11-15 | 11-16 |
| U1.6 | Stage change & transfer | M | | 11-15 | 11-16 | 11-16 | 11-16 | 11-16 | 11-16 | 11-16 |
| U1.7 | Collection counts | S | T-3, D-15, D-17 | 11-16 | 11-16 | 11-16 | 11-16 | 11-17 | 11-17 | 11-17 |
| U1.8 | Review queue & corrections | M | | 11-17 | 11-17 | 11-17 | 11-17 | 11-17 | 11-18 | 11-18 |
| U1.9 | Zoho reference link (moved to Phase 3, with U3.2) | S | T-4 | · | · | · | · | · | · | · |
| U1.10a | V.2 data migration: importer and dry run | L | T-1, T-5 | 11-19 | 11-19 | 11-19 | 11-20 | 11-20 | 11-22 | 11-22 |
| U1.10b | V.2 data migration: production load | S | U1.10a | 11-22 | 11-22 | 11-22 | 11-22 | 11-22 | 11-22 | 11-22 |
| U1.11 | Correct a batch's container | S | | 12-02 | 12-02 | 12-02 | 12-03 | 12-03 | 12-03 | 12-08 |
| U1.12 | Bought plants join the Portfolio without a Zoho link | S | D-43; U1.2 | 12-08 | 12-08 | 12-09 | 12-09 | 12-09 | 12-10 | 12-10 |
| **R1** | **MVP go-live** | | D-10 | | | | | | | · |

Gate log: [Phase 1](gate-log/phase-1.md)

## Phase 2 — Lab depth

| Unit | Name | Size | Blocked by | G0 | G1 | G2 | G3 | G4 | G5 | G6 |
|---|---|:-:|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| U2.1 | Culture line view | M | | 12-15 | 12-15 | 12-16 | 12-16 | 12-16 | 12-16 | 12-16 |
| U2.2 | Subculture due alerts | S | D-11 | 12-22 | 12-22 | 12-23 | 12-23 | 12-23 | 12-24 | 12-24 |
| U2.3 | Lineage tree viewer | M | | · | · | · | · | · | · | · |
| U2.4 | Photos & attachments | M | | · | · | · | · | · | · | · |
| U2.5 | Acclimatization | M | D-06 | · | · | · | · | · | · | · |
| U2.7 | Needs attention list | M | D-27 | · | · | · | · | · | · | · |
| U2.8 | Discord attention alerts | M | D-27, D-30 | · | · | · | · | · | · | · |
| U2.6 | ~~Vessel tracking~~ **Won't Do** (D-02) | L | | — | — | — | — | — | — | — |
| **R2** | **Lab depth** | | | | | | | | | · |

Gate log: [Phase 2](gate-log/phase-2.md)

## Phase 3 — Media, materials & locations

| Unit | Name | Size | Blocked by | G0 | G1 | G2 | G3 | G4 | G5 | G6 |
|---|---|:-:|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| U3.1 | Storage location hierarchy | M | | · | · | · | · | · | · | · |
| U3.2 | Zoho vendor copy (read-only) | S | D-30, D-31 | · | · | · | · | · | · | · |
| U3.3 | Materials & chemical lots | L | | · | · | · | · | · | · | · |
| U3.4a | Media formulation templates: recipes, versions, permission | M | | 11-23 | 11-25 | 11-25 | 11-25 | 11-26 | 11-27 | 11-27 |
| U3.4b | Media formulation templates: comments, results | M | U3.4a (D-24 for multiplication) | 11-23 | 12-01 | 12-01 | 12-01 | 12-01 | 12-02 | 12-02 |
| U3.5 | Media batch preparation | L | D-12 | · | · | · | · | · | · | · |
| U3.6 | Push plant and selling-unit items to Zoho Books | M | U3.2, U1.9, U5.2 | · | · | · | · | · | · | · |
| **R3** | **Media & materials** | | | | | | | | | · |

Gate log: [Phase 3](gate-log/phase-3.md)

## Phase 4 — Workflow & documentation

| Unit | Name | Size | Blocked by | G0 | G1 | G2 | G3 | G4 | G5 | G6 |
|---|---|:-:|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| U4.1 | Tasks & calendar | M | | · | · | · | · | · | · | · |
| U4.2 | Auto subculture tasks | S | D-11 | · | · | · | · | · | · | · |
| U4.3 | Protocol definitions | M | | · | · | · | · | · | · | · |
| U4.4 | Protocol execution runner | L | | · | · | · | · | · | · | · |
| U4.5 | QR label printing | M | | · | · | · | · | · | · | · |
| U4.6 | QR scanning & lookup | M | | · | · | · | · | · | · | · |
| U4.7 | Document management | M | | · | · | · | · | · | · | · |
| U4.8 | Culture label workflow | M | D-18 | · | · | · | · | · | · | · |
| **R4** | **Workflow** | | | | | | | | | · |

Gate log: [Phase 4](gate-log/phase-4.md)

## Phase 5 — Analytics & monitoring

| Unit | Name | Size | Blocked by | G0 | G1 | G2 | G3 | G4 | G5 | G6 |
|---|---|:-:|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| U5.1a | Metrics: contamination and output | M | D-24 | 12-03 | 12-03 | 12-03 | 12-04 | 12-04 | 12-05 | 12-05 |
| U5.1b | Metrics: growth | M | D-24 | 12-03 | 12-05 | 12-05 | 12-05 | 12-05 | 12-06 | 12-06 |
| U5.2 | Availability calculation | S | T-2, D-06, D-23, D-34 | 12-07 | 12-07 | 12-07 | 12-07 | 12-07 | 12-08 | 12-08 |
| U5.3 | Dashboard & charts | M | | 12-10 | 12-10 | 12-10 | 12-10 | 12-10 | 12-12 | 12-12 |
| U5.4 | Report builder & export | L | | · | · | · | · | · | · | · |
| U5.5 | GPS mapping | S | | · | · | · | · | · | · | · |
| U5.6 | Environmental telemetry | M | U3.1, D-30, D-31 | 01-01 | · | · | · | · | · | · |
| U5.8a | Plants figure for plant and vessel batches | L | U5.3 | 12-12 | 12-12 | 12-13 | 12-13 | 12-14 | 12-14 | 12-14 |
| U5.8b | Moves and subculture across count units | M | U5.8a | 12-12 | 12-14 | 12-14 | 12-14 | 12-15 | 12-15 | 12-15 |
| U5.10 | Retire the mg count unit | S | | 12-16 | 12-16 | 12-17 | 12-17 | 12-17 | 12-17 | 12-17 |
| U5.7 | Reservations | M | U5.8a, D-20, D-29, D-33 | 12-29 | 12-29 | 12-30 | 12-30 | 12-30 | 01-01 | 01-01 |
| U5.9 | Quarantine a whole batch in place | M | | · | · | · | · | · | · | · |
| U5.11 | Subculture with no units taken (cuttings) | S | | 12-19 | 12-29 | 12-29 | 12-29 | 12-29 | 01-01 | 01-01 |
| U5.12 | Reservation request note (after U5.7 release) | S | U5.7 | · | · | · | · | · | · | · |
| **R5** | **Analytics** | | | | | | | | | · |

Gate log: [Phase 5](gate-log/phase-5.md)

## Phase 6 — Infrastructure & security

| Unit | Name | Size | Blocked by | G0 | G1 | G2 | G3 | G4 | G5 | G6 |
|---|---|:-:|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| U6.1 | TOTP 2FA & recovery codes | M | | · | · | · | · | · | · | · |
| U6.2 | Encrypted backups & restore | M | | · | · | · | · | · | · | · |
| U6.3 | Universal CSV export | S | | · | · | · | · | · | · | · |
| U6.4 | Customization | M | | · | · | · | · | · | · | · |
| U6.5 | Sandbox mode | M | | · | · | · | · | · | · | · |
| U6.6 | Operational hardening | M | | · | · | · | · | · | · | · |
| **R6** | **Hardening** | | | | | | | | | · |

Gate log: [Phase 6](gate-log/phase-6.md)

## Gate log

Record every failed gate and every sign-off with notes, in the file for the unit's
phase: `U3.4a` goes in [gate-log/phase-3.md](gate-log/phase-3.md). Each phase table above links to its file.
| 2026-11-23 | U1.10b / housekeeping | In review | Branch `chore/remove-plants-add-and-v2import`: migration `plants 0008` deletes the `plants_add` flag (on or off, audited as System; undo is a no-op), the flag check and `insert_plant` split are gone (Register is open to every role that may log work), the `v2import` app, `import_v2` and `uat/u1_10a_g5.sh` are removed, runbook import section replaced by a pointer. Suite: 6530 passed, 2 timing / phone-e2e failures that pass on re-run. Needs a release with a migration (stop the app first, as for U1.1). Not done: deleting `~/v2-export` and `~/v2-reports` on the production Mac (Owner) | Claude |
