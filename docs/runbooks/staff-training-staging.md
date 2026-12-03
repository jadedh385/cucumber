# Training plan · Learning Cucumber on staging (TC staff)

**For:** one TC staff member, working alone. **Owner of the plan:** the developer.
**Environment:** the staging app (Asus, practice data only), on desktop or mobile.
Cucumber is the plant-lab inventory app; the SOPs are the exercises.

## Boundaries

| Trainee does | Trainee never does |
|---|---|
| Log in to **staging** with a **Tech** account | Touch production, or the repo / code / migrations |
| Register plants, start batches, log events on staging | Run commands on a server (no SSH) |
| Report in the weekly note | Edit reference lists, promote plants (Supervisor or Admin) |

The developer's Phase 1 migration (the V.2 import, U1.10a) runs on **local and
production**. Staging holds practice data only (Asus runbook, Rules), so the
two never share data. If staging is down or reset, the trainee waits; the
developer's work is not touched.

## One-time setup (developer, about 1 hour)

1. Create a **Tech** account on staging for the trainee (not Supervisor/Admin).
2. Add their email to the Cloudflare Access `Staff` policy for `Cucumber staging`
   ([runbook](cloudflare-access.md)). Do **not** add `Cucumber Staging SSH`.
3. Send them: [staff-tutorial.md](staff-tutorial.md) (the trainee's step-by-step copy), the staging address,
   `Plant Inventory V.3 SOP V.2.md`. Run the kickoff with [staff-training-meeting.md](staff-training-meeting.md).
4. Reset staging to a clean state (practice data only), so the exercises start from the same screen for everyone. The exercises create their own records, so nothing needs seeding.
5. Trainee check: logs in on both desktop and mobile and sees the Home page.
   Not working → they report it as a blocker (below).

## How the trainee practises alone

- **Exercise sheet:** each phase has numbered exercises. Name test records with
  the prefix `TRAIN-<initials>-` so they are easy to find.
- **Answer key:** each exercise lists the **expected result on screen** (a
  count, a status, a history line). Wrong result: redo it once, then check the
  *Fix a mistake* step (SOP-10) and note it for the weekly report.
- **Checklist after every exercise:** right location · right stage · quantity
  matches what I typed · event shows in the history under my name.

## Phases

### Phase 1 · Orientation
- **Goal:** know the words, the roles and where things are.
- **Read, in order:** SOP §1–2, §3 (codes, stages, locations: Lab and Nursery), §7 (roles).
- **Do:** log in; open Home, Plants, a batch (from a plant page), Account and Practice; search 3 plants.
  A Tech has no Batches menu item and no review queue, so do not ask for them.
- **Exit:** from memory, write what Tech can and cannot do (§7 table, no peeking)
  and mark it against the table. All rows correct.

### Phase 2 · Register and start
- **Goal:** put a plant and its first batch into the app correctly.
- **Read:** SOP-1, SOP-3.
- **Do:** search before creating (duplicate check). Register 2 plants
  (`TRAIN-` prefix), one `Candidate`, one held. Start a lab batch (P0) on the second.
- **Answer key:** Candidate has no batch; held plant shows `PLT-` ID and a batch
  at Lab, stage P0, with an `Intake` line.
- **Exit:** 2 plants and 1 batch exist, checklist ticked, 0 duplicates.

### Phase 3 · Routine events
- **Goal:** do the daily jobs without help.
- **Read:** SOP-4 (subculture), SOP-5 (stage change), SOP-12 (split), SOP-11 (loss).
- **Do:** subculture the batch (children appear); change stage; split one
  child; record a loss of 2 units.
- **Answer key:** after each step the quantities add up (parent out = children
  in, minus recorded losses). Staff can read the history and explain each line.
- **Exit:** 4 exercises done, every quantity reconciles on paper.

### Phase 4 · Problems, counts and fixes
- **Goal:** handle contamination, counts and mistakes.
- **Read:** SOP-9 (quarantine), SOP-6 (collection count), SOP-10 (fix a mistake).
- **Do:** quarantine 2 units then release; do a collection count; deliberately
  make one wrong entry and **Void it inside 10 minutes**; make another and,
  after 10 minutes, ask the developer (acting as reviewer) to Correct it.
- **Exit:** Void works inside 10 min; after 10 min the trainee has no Void or
  Correct button and knows to ask a reviewer. The developer sees the late entry
  in the review queue and corrects it. Trainee explains why they cannot fix it themselves.

### Phase 5 · Dry run
- **Goal:** one full realistic day, unaided, timed.
- **Do:** from a written list of 10 tasks (developer writes it once, 20 min),
  complete them on staging with no help.
- **Exit:** all 10 done with the checklist ticked and ≤ 2 wrong results
  (checked against the answer key). Then the trainee is ready for production
  use once the Owner enables it.

## Reporting

| What | How | When |
|---|---|---|
| Progress note | Message to the developer: phase, exercises done, wrong results | **Friday, end of day** |
| Blocker | Message now: what I did, what I saw, screenshot, URL | **Immediately**, then move to the next exercise |
| Phase exit | One line: "Phase N exit met" | On the day it is met |

The developer replies to blockers within **1 working day**.

## Developer time cost

| Item | Time |
|---|---|
| One-time setup (account, Cloudflare, send files) | 1 h |
| Write the Phase 5 task list | 20 min |
| Per week: read the Friday note (5 min) + answer blockers (≈ 25 min) | ≈ 30 min/week |
| **Total** | **1.3 h once, then ≈ 0.5 h per week while the training runs** |

If blockers exceed 1 h/week, pause the trainee at the next phase boundary
instead of interrupting Phase 1 work.

## Open questions for the developer

None.
