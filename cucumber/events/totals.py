"""Reads over events as they count now, in SQL (U3.4b G5, U5.1b F17).

For reads over thousands of batches, where loading every event took seconds.
It restates three rules in SQL: which events count and with what values
(`Event.objects.effective_events_of`), which one is the medium entry
(`projection.medium_entry`), and what the counts found
(`projection.count_differences`). Change them together;
`tests/test_totals.py` compares the two.
"""

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from django.db import connection

from cucumber.core.dates import BANGKOK
from cucumber.events.projection import Effective
from cucumber.references.fixed import Action

# The events as they count now: `batches` and `actions` (the original's) limit
# them, None for all. `effective` is MATERIALIZED: the totals read it three
# times, and it is faster that way.
EFFECTIVE_SQL = """
WITH newest_fix AS (
    SELECT DISTINCT ON (c.corrects_event_id) c.*
    FROM events c
    WHERE (%(batches)s::bigint[] IS NULL OR c.batch_id = ANY(%(batches)s::bigint[]))
        AND c.action = 'correction'
        AND NOT EXISTS (SELECT 1 FROM events v WHERE v.voids_event_id = c.id)
    ORDER BY c.corrects_event_id, c.id DESC
), effective AS MATERIALIZED (
    SELECT e.id, e.batch_id, e.action, e.operation_id, now_.*
    FROM events e
    LEFT JOIN newest_fix f ON f.corrects_event_id = e.id
    CROSS JOIN LATERAL (SELECT
        CASE WHEN f.id IS NULL THEN e.occurred_at ELSE f.occurred_at END
            AS occurred_at,
        CASE WHEN f.id IS NULL THEN e.qty_in ELSE f.qty_in END AS qty_in,
        CASE WHEN f.id IS NULL THEN e.qty_out ELSE f.qty_out END AS qty_out,
        CASE WHEN f.id IS NULL THEN e.counted_qty ELSE f.counted_qty END
            AS counted_qty,
        CASE WHEN f.id IS NULL THEN e.media_code ELSE f.media_code END
            AS media_code,
        CASE WHEN f.id IS NULL THEN e.stage_to ELSE f.stage_to END AS stage_to
    ) AS now_
    WHERE (%(batches)s::bigint[] IS NULL OR e.batch_id = ANY(%(batches)s::bigint[]))
        AND (%(actions)s::text[] IS NULL OR e.action = ANY(%(actions)s::text[]))
        AND e.action NOT IN ('void', 'correction')
        AND NOT EXISTS (SELECT 1 FROM events v WHERE v.voids_event_id = e.id)
)
"""

# `counted_up` needs no walk through the counts: a count sets the total, so the
# counts' differences net to the last count's number less every other event
# before it. 0 with no count.
TOTALS_SQL = (
    EFFECTIVE_SQL  # noqa: S608  # constants only; every value is a parameter
    + """
, last_count AS (
    SELECT DISTINCT ON (batch_id) batch_id, occurred_at, id, counted_qty
    FROM effective
    WHERE action = 'count' AND counted_qty IS NOT NULL
    ORDER BY batch_id, occurred_at DESC, id DESC
), sums AS (
    SELECT e.batch_id,
        coalesce(sum(e.qty_in) FILTER (WHERE e.action = 'transfer'), 0)
            AS transferred_in,
        coalesce(sum(e.qty_out) FILTER (WHERE e.action = ANY(%(out_by)s)), 0)
            AS units_out,
        coalesce(max(c.counted_qty) - coalesce(sum(e.qty_in - e.qty_out) FILTER (
            WHERE e.action <> 'count'
                AND (e.occurred_at, e.id) < (c.occurred_at, c.id)
        ), 0), 0) AS counted_up
    FROM effective e
    LEFT JOIN last_count c ON c.batch_id = e.batch_id
    GROUP BY e.batch_id
), entry AS (
    SELECT DISTINCT ON (batch_id) *
    FROM effective
    WHERE qty_in <> 0 AND media_code <> ''
    ORDER BY batch_id, occurred_at DESC, id DESC
)
SELECT s.batch_id, s.transferred_in, s.units_out, s.counted_up,
    n.id, n.action, n.occurred_at, n.qty_in, n.qty_out, n.counted_qty,
    n.media_code, n.stage_to
FROM sums s
LEFT JOIN entry n ON n.batch_id = s.batch_id
"""
)

# The dates are filtered outside the join (`OFFSET 0` keeps them there): inside
# it, PostgreSQL expects few sessions and joins row by row, 4 s at 10× (U5.3 G5).
SESSIONS_SQL = (
    EFFECTIVE_SQL  # noqa: S608  # constants only; every value is a parameter
    + """
SELECT * FROM (
    SELECT s.batch_id, s.id, s.action, s.occurred_at, s.qty_in, s.qty_out,
        s.counted_qty, s.media_code, s.stage_to,
        i.batch_id AS child, i.qty_in AS child_qty_in
    FROM effective s
    LEFT JOIN effective i
        ON i.operation_id = s.operation_id AND i.action = 'intake'
    WHERE s.action = 'subculture'
    OFFSET 0
) AS found
WHERE (%(since)s::timestamptz IS NULL OR occurred_at >= %(since)s)
    AND (%(before)s::timestamptz IS NULL OR occurred_at < %(before)s)
ORDER BY occurred_at, id, child
"""
)

EVENT_COLUMNS = """
SELECT batch_id, id, action, occurred_at, qty_in, qty_out, counted_qty,
    media_code, stage_to
FROM effective
"""
IN_BATCH_ORDER = " ORDER BY batch_id, occurred_at, id"
STAGE_EVENTS_SQL = (
    EFFECTIVE_SQL
    + EVENT_COLUMNS
    + "WHERE stage_to IS NOT NULL OR (qty_in <> 0 AND media_code <> '')"
    + IN_BATCH_ORDER
)
EVENTS_SQL = EFFECTIVE_SQL + EVENT_COLUMNS + IN_BATCH_ORDER


@dataclass(frozen=True)
class BatchTotals:
    """A batch's effective events, added up."""

    entry: Effective | None = None  # its `medium_entry`
    transferred_in: int = 0  # every Transfer's units in, the entry's included
    units_out: int = 0  # by the actions asked for
    counted_up: int = 0  # its counts' differences, netted


def batch_totals(
    batch_ids: Collection[int], out_by: Collection[str]
) -> dict[int, BatchTotals]:
    """By batch id; a batch with no effective event isn't listed."""
    if not batch_ids:
        return {}
    with connection.cursor() as cursor:
        cursor.execute(
            TOTALS_SQL,
            {
                "batches": list(batch_ids),
                "actions": None,
                "out_by": [str(each) for each in out_by],
            },
        )
        return {
            batch_id: BatchTotals(
                entry=None if entry[0] is None else Effective(*entry),
                transferred_in=transferred_in,
                units_out=units_out,
                counted_up=counted_up,
            )
            for batch_id, transferred_in, units_out, counted_up, *entry in (
                cursor.fetchall()
            )
        }


@dataclass(frozen=True)
class SubcultureSession:
    """An effective `subculture` event and what its own operation made (F1)."""

    batch_id: int  # the parent
    event: Effective
    made: tuple[tuple[int, int], ...]  # (child batch id, units in), by id


def sessions(first: date | None, last: date | None) -> tuple[SubcultureSession, ...]:
    """The sessions dated from `first` to `last` (Bangkok dates, inclusive, None
    for no limit), oldest first."""
    params = {
        "batches": None,
        "actions": [Action.SUBCULTURE.value, Action.INTAKE.value],
        "since": None if first is None else midnight(first),
        "before": None if last is None else midnight(last + timedelta(days=1)),
    }
    found: dict[Effective, tuple[int, list[tuple[int, int]]]] = {}
    for batch_id, *values, child, qty_in in rows(SESSIONS_SQL, params):
        made = found.setdefault(Effective(*values), (batch_id, []))[1]
        if child is not None:
            made.append((child, qty_in))
    return tuple(
        SubcultureSession(batch_id, event, tuple(made))
        for event, (batch_id, made) in found.items()
    )


def _listed(batches: Collection[int] | None) -> list[int] | None:
    return None if batches is None else list(batches)


def stage_events(
    batches: Collection[int] | None = None,
) -> dict[int, tuple[Effective, ...]]:
    """By batch id, oldest first: every effective event with a `stage_to`, and
    every one that brought units in with a medium. `batches` keeps those
    batches' only (U2.1 F3)."""
    # Only these carry a stage or bring units in (`models.SHAPES`, the writers).
    actions = [Action.INTAKE.value, Action.TRANSFER.value, Action.STAGE_CHANGE.value]
    return by_batch(
        rows(STAGE_EVENTS_SQL, {"batches": _listed(batches), "actions": actions})
    )


def first_intakes(
    batches: Collection[int] | None = None,
) -> dict[int, Effective]:
    """By batch id: its first effective Intake, with or without a stage.
    `batches` keeps those batches' only (U2.1 F3)."""
    params = {"batches": _listed(batches), "actions": [Action.INTAKE.value]}
    return {
        batch_id: events[0]
        for batch_id, events in by_batch(rows(EVENTS_SQL, params)).items()
    }


def rows(sql: str, params: Mapping[str, Any]) -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return list(cursor.fetchall())


def by_batch(found: list[tuple[Any, ...]]) -> dict[int, tuple[Effective, ...]]:
    grouped: defaultdict[int, list[Effective]] = defaultdict(list)
    for batch_id, *values in found:
        grouped[batch_id].append(Effective(*values))
    return {batch_id: tuple(events) for batch_id, events in grouped.items()}


def midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=BANGKOK)
