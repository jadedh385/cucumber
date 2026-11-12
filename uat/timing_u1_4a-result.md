# U1.4a 10× timing, Mac, 2026-11-12 17:44, load 3.66 3.66 4.39

## Pages

| Page, as | Queries | Median | p95 |
|---|--:|--:|--:|
| Batch page and history, typical | 11 | 14.6 ms | 25.7 ms |
| Batch page and history, busy, 2,000 events | 11 | 205.4 ms | 465.0 ms |
| Count page, busy batch | 6 | 8.0 ms | 12.7 ms |
| Contamination page, busy batch | 7 | 9.2 ms | 20.3 ms |
| Out page, busy batch | 7 | 9.8 ms | 14.2 ms |
| Sale page, busy batch | 7 | 14.9 ms | 35.9 ms |
| Loss page, busy batch | 7 | 17.5 ms | 50.2 ms |

## Saves

| Save | Median | p95 |
|---|--:|--:|
| Count, typical batch | 19.0 ms | 63.9 ms |
| Contamination, typical batch | 16.8 ms | 35.7 ms |
| Out, typical batch | 15.1 ms | 29.7 ms |
| Sale, typical batch | 16.2 ms | 33.5 ms |
| Loss, typical batch | 12.2 ms | 17.3 ms |
| Count, busy batch | 150.3 ms | 730.7 ms |

## Slowest statements (the limit is 10 s)

| Took | Statement |
|--:|---|
| 402.2 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
| 246.0 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
| 189.2 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
| 147.1 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
| 137.3 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
