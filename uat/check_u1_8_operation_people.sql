-- U1.8 G5 (G4 database review M1): does any operation have events that differ
-- in staff_id or recorded_by? Read-only. Zero rows = confirmed, nothing to fix.
-- Any row = the queue can show an item the Supervisor cannot mark checked;
-- then change the Supervisor rule to the NOT EXISTS form (design §16).
--
--   psql "$DATABASE_URL" -f uat/check_u1_8_operation_people.sql
SELECT operation_id,
       count(*)                      AS events,
       count(DISTINCT staff_id)      AS staff_ids,
       count(DISTINCT recorded_by)   AS recorders
FROM events
GROUP BY operation_id
HAVING count(DISTINCT staff_id) > 1 OR count(DISTINCT recorded_by) > 1
ORDER BY operation_id;

-- For context: how much there is to check.
SELECT count(DISTINCT operation_id) AS operations,
       count(*)                     AS events,
       count(*) FILTER (WHERE staff_id IS NULL) AS events_without_staff
FROM events;
