"""One row of totals a batch, added up in the database (U3.4b G5).

For reads over thousands of batches, where loading every event took seconds.
It restates three rules in SQL: which events count and with what values
(`Event.objects.effective_events_of`), which one is the medium entry
(`projection.medium_entry`), and what the counts found
(`projection.count_differences`). Change them together;
`tests/test_totals.py` compares the two.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date

from django.db import connection

from cucumber.events.projection import Effective

# `counted_up` needs no walk through the counts: a count sets the total, so the
# counts' differences net to the last count's number less every other event
# before it. 0 with no count.
# `effective` is MATERIALIZED because it is read three times: faster that way.
TOTALS_SQL = """
WITH newest_fix AS (
    SELECT DISTINCT ON (c.corrects_event_id) c.*
    FROM events c
    WHERE c.batch_id = ANY(%(batches)s) AND c.action = 'correction'
        AND NOT EXISTS (SELECT 1 FROM events v WHERE v.voids_event_id = c.id)
    ORDER BY c.corrects_event_id, c.id DESC
), effective AS MATERIALIZED (
    SELECT e.id, e.batch_id, e.action, now_.*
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
    WHERE e.batch_id = ANY(%(batches)s) AND e.action NOT IN ('void', 'correction')
        AND NOT EXISTS (SELECT 1 FROM events v WHERE v.voids_event_id = e.id)
), last_count AS (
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
            {"batches": list(batch_ids), "out_by": [str(each) for each in out_by]},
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
    raise NotImplementedError("U5.1b G3")


def stage_events() -> dict[int, tuple[Effective, ...]]:
    """By batch id, oldest first: every effective event with a `stage_to`, and
    every one that brought units in with a medium."""
    raise NotImplementedError("U5.1b G3")
