# U1.8 10× timing, Mac, 2026-11-17 23:33, load 5.55 5.33 5.12

/Users/jadedh/Documents/Claude/cucumber/.venv/lib/python3.13/site-packages/django/core/handlers/base.py:61: UserWarning: No directory at: /Users/jadedh/Documents/Claude/cucumber/staticfiles/
  mw_instance = middleware(adapted_handler)
2026-11-17 19:33:30,301 INFO cucumber.accounts.signals: login ok account=5
2026-11-17 19:33:38,350 INFO cucumber.accounts.signals: login ok account=6
## Pages

| Page | Queries | Median | p95 | Target |
|---|--:|--:|--:|--|
| Queue, Admin, All | 14 | 207.3 ms | 620.4 ms | < 300 ms |
| Queue, Supervisor, week 2026-W47 | 14 | 229.3 ms | 277.2 ms | < 300 ms |
| Home, Supervisor | 11 | 2064.8 ms | 2405.9 ms | < 150 ms |

`waiting_count` alone (home link): median 60.3 ms, p95 84.1 ms (target < 150 ms)

## Mark 25 items

Median 6.7 ms, p95 13.0 ms (target < 70 ms)

## Slowest statements (the limit is 10 s)

| Took | Statement |
|--:|---|
| 1,066.2 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
| 642.9 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
| 441.2 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
| 402.0 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
| 396.5 ms | `SELECT "events"."id" AS "id", "events"."batch_id" AS "batch_id", "events"."action" AS "action", "events"."corr` |
