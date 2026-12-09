# Improvements

Small changes to released behaviour that aren't roadmap units, so they don't go
through G0–G6. Each one needs a test, a review, green CI, a check on staging and
a line in the [release note](release-process.md).

A change belongs in [tracker.md](tracker.md) as a unit instead if it changes the
database, permissions, an SOP rule or a [logged decision](decisions.md).

IDs are never reused. `·` = not released.

| ID | Change | Done when | Open question | Added | Released |
|---|---|---|---|---|---|
| I-1 | Partial genus search on Plants | Given plants in genus Alocasia (code `ALC`), when someone searches the full code (`ALC`) or the first 3 or more letters of the name (`alo`), in any case, then every Alocasia plant is listed, along with any plant whose name matches the term. Followed by more words (`ALC velvet`), it narrows to that genus; if nothing in the genus matches, the whole text is searched as a name. Partial codes (`AL`) and partial SKUs (`PHL00`) match no genus. | Answered 12-08 (Owner): as in "Done when". Replaces the genus-code half of U1.1 review F14. | 12-08 | · |
| I-2 | Status filter on Plants: Collection, Portfolio | Given plants of several statuses, when someone picks Collection (or Portfolio), then only plants with that status are listed. | | 12-08 | · |
| I-3 | Default Plants list | Given no search and no filter, when the page opens, then only Collection and Portfolio plants are listed. | Built as proposed: a search with no filter still finds Candidate and Retired plants, so nobody registers a duplicate. | 12-08 | · |
