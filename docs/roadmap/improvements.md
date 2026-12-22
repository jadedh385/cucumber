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
| I-4 | Seller search in the Plants search box | Given plants with different "Seller or source note" text, when someone types in the existing search box, then the results update as they type and include plants whose note contains that text, in any case, with outer and repeated spaces ignored, marked "Matched seller"; no second box. A seller name that starts like a genus is still found. A complete plant ID jumps to the plant only on Enter or the search button, never while typing. It combines with status, survives paging and reload, works with Enter without JavaScript, and says so when nothing matches. Typed searches all go in this one box; picked filters (status, later availability, then source) are buttons or a list, added only when there is a daily use, and share one filter form and one function that narrows the plants before searching, ID matches included. | Answered 12-21 (Owner): seller goes in the existing search box. Open: (1) Is the free-text note good enough until Zoho sellers exist (U3.2, U1.9)? (2) A seller search with no status picked covers every status but Voided, as search does today (proposed): right? (3) Do production notes name the seller? | 12-21 | 12-22 (2026.12.13) |
