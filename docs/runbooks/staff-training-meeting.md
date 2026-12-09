# Staff training kickoff meeting (overview, demo, hand-off)

**For:** the developer, to run the meeting. **Length:** 45 min. **Where:** the staging app on a laptop, plus the
trainee's phone. **Hand-off document:** [staff-tutorial.md](staff-tutorial.md).

## Before the meeting (30 min)

- [ ] Staging reset to clean practice data; your demo account is **Tech** (so you show what they will see).
- [ ] Trainee's **Tech** account exists and the email is on the Cloudflare Access `Staff` policy ([runbook](cloudflare-access.md)).
- [ ] Fill in the practice address in the tutorial copy you send. Send tutorial and the SOP after the meeting, not before.
- [ ] Rehearse the demo once. Use the name `TRAIN-DEMO ...` for what you create.

## Agenda

| Min | Part | What to say or do |
|---|---|---|
| 5 | **Why** | Cucumber replaces the spreadsheet. One place for plants, batches and every event. Mistakes are fixed by recording, never by erasing, so the history stays trustworthy. |
| 5 | **The map** | Plant → Batch → Events. Lab and Nursery. Stages P0, P1, P2, A1, P4. Roles: Tech logs work; Supervisor and Admin review. Show SOP section 3 and 7. |
| 20 | **Live demo** | See the script below. Do it on staging, on the phone as well as the laptop. |
| 5 | **How the practice works** | Practice banner, `TRAIN-` names, five sessions, four-point check, nothing here is real. |
| 5 | **Hand-off and questions** | Give the tutorial. Explain Friday note, blocker rule, 1-day reply. Agree when Session 1 starts. |

## Demo script (20 min)

1. **Home and Plants.** Show the tiles and **Search plants**. Say: always search first.
2. **Register a plant** (*Yes, we have it*). Point out the `PLT-` ID and that the banner says practice.
3. **Start a batch** at Lab, P0. Show the **Intake** line in the history.
4. **Subculture** it into 2 children, with 1 contaminated thrown away. Show how the numbers add up.
5. **Change stage** and **Split** one child. Show the new batch and the history.
6. **Loss** of 1, then **Void** it within 10 minutes. Show it leaves the totals but stays in the history.
7. **Quarantine** 1 unit, then **Release** the child.
8. **Collection count** from Home.
9. **What a Tech cannot do:** no Void button on an old entry; no review queue on Home. Say who fixes it
   (Supervisor or Admin) and how to ask.
10. Switch to the phone and repeat step 3 to show the phone layout.

**Do not demo:** reference lists, Staff, promoting plants (Supervisor or Admin), or anything on production.

## Likely questions

| Question | Answer |
|---|---|
| Is this real data? | No. Staging only. The banner says so. |
| Can I break it? | No. Try things. |
| I made a mistake an hour ago | Message you or a Supervisor with the batch and what is wrong. A reviewer corrects it. |
| When do I use it for real? | After Session 5, once Jade enables it for production. |
| What if the app is down? | Wait; message you. Your Phase 1 work is not affected. |

## After the meeting (10 min)

Send the tutorial, the SOP and the address. Note the date Session 1 starts and diary the first Friday note.
