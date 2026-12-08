# Improvements

Small changes to released behaviour that aren't roadmap units, so they don't go
through G0–G6. Each one needs a test, a review, green CI, a check on staging and
a line in the [release note](release-process.md).

A change belongs in [tracker.md](tracker.md) as a unit instead if it changes the
database, permissions, an SOP rule or a [logged decision](decisions.md).

IDs are never reused. `·` = not released.

| ID | Change | Done when | Open question | Added | Released |
|---|---|---|---|---|---|
| I-1 | Partial genus search on Plants | Given plants in genus Alocasia, when someone searches a partial term such as "ALC", then every plant whose genus matches is listed. | Is "ALC" a genus code, a genus name, or the start of either? "ALC" is not a run of letters in "Alocasia". | 12-08 | · |
| I-2 | Status filter on Plants: Collection, Portfolio | Given plants of several statuses, when someone picks Collection (or Portfolio), then only plants with that status are listed. | | 12-08 | · |
| I-3 | Default Plants list | Given no search and no filter, when the page opens, then only Collection and Portfolio plants are listed. | Should a search still find Candidate and Retired plants? Proposed: yes, so nobody registers a duplicate. | 12-08 | · |
