"""The words of the Change stage and Transfer pages (U1.6 design §5.3): the
check step, the done messages and the existing-batch choices. Presentation
only; no rule lives here.
"""

from django.db.models import QuerySet
from django.utils.translation import gettext as _

from cucumber.batches.models import Batch
from cucumber.batches.pages import count_text, name_of
from cucumber.batches.subculture_pages import seq_of
from cucumber.events.moves import Move
from cucumber.events.previews import MovePreview
from cucumber.references.fixed import count_words
from cucumber.references.models import Location


def destination_choices(batches: QuerySet[Batch]) -> list[tuple[int, str]]:
    """`PHL004 · B003 · P4 · 40 vessels` for each batch a transfer may join."""
    return [
        (b.pk, " · ".join(p for p in (name_of(b), b.stage_id, count_text(b)) if p))
        for b in batches
    ]


def stage_summary(batch: Batch, stage_code: str, preview: MovePreview) -> str:
    """`PHL004 · B001 · 24 vessels: P2 → A1.`; a backdated change behind a newer
    one says the stage stays (F6)."""
    name = name_of(batch)
    words = _("%(name)s · %(held)s: %(now)s → %(to)s.") % {
        "name": name,
        "held": count_text(batch),
        "now": batch.stage_id or "—",
        "to": stage_code,
    }
    [after] = preview.after
    if after.stage_id == stage_code:
        return words
    stays = _("%(name)s stays at %(stage)s: a later entry sets %(stage)s.") % {
        "name": name,
        "stage": after.stage_id,
    }
    return f"{words} {stays}"


def stage_done(batch: Batch) -> str:
    return _("Stage changed: %(name)s is at %(stage)s.") % {
        "name": name_of(batch),
        "stage": batch.stage_id,
    }


def place_of(batch: Batch) -> str:
    return str(batch.location.label)


def transfer_summary(source: Batch, move: Move, preview: MovePreview) -> str:
    """What the check step says a transfer will save (§5.3). A new batch's
    number is only a preview, so it isn't named (F7)."""
    after = {b.pk: b for b in preview.after}
    moved = count_words(source.count_unit, move.qty)
    lines = []
    if move.destination_id is None:
        [new] = [b for pk, b in after.items() if pk not in preview.before]
        head = _(
            "%(moved)s from %(name)s (%(here)s) to a new batch at the %(there)s"
        ) % {
            "moved": moved,
            "name": name_of(source),
            "here": place_of(source),
            "there": place_of(new),
        }
        medium = move.media_code if new.location_id == Location.LAB else None
        if new.count_unit == source.count_unit:
            container = _("in %(container)s, as now.") % {
                "container": source.container_type.label
            }
        else:  # the units change: say the number in and the new container
            head += ", " + _("%(held)s") % {"held": count_text(new)}
            container = _("in %(container)s.") % {"container": new.container_type.label}
        lines.append(
            ", ".join([head, *[p for p in (new.stage_id, medium) if p], container])
        )
    else:
        into = after[move.destination_id]
        if into.count_unit != source.count_unit:
            moved += " " + _("(%(held)s in)") % {
                "held": count_words(into.count_unit, move.qty_in or 0)
            }
        lines.append(
            _(
                "%(moved)s from %(name)s (%(here)s)"
                " into %(into)s (%(there)s, %(stage)s)."
            )
            % {
                "moved": moved,
                "name": name_of(source),
                "here": place_of(source),
                "into": name_of(into),
                "there": place_of(into),
                "stage": into.stage_id or "—",
            }
        )
    lines += [
        holds_line(preview.before[pk], after[pk]) for pk in sorted(preview.before)
    ]
    if move.destination_id is not None and after[move.destination_id].stage_id:
        into = after[move.destination_id]
        lines.append(
            _("The units take %(seq)s's stage, %(stage)s.")
            % {"seq": seq_of(into), "stage": into.stage_id}
        )
    return " ".join(lines)


def holds_line(before: Batch, after: Batch) -> str:
    return _("%(name)s will hold %(after)s (now %(before)d).") % {
        "name": name_of(before),
        "after": count_text(after),
        "before": before.live_count,
    }


def transfer_done(source: Batch, made: list[Batch], destination: Batch | None) -> str:
    """`Transfer saved. PHL004 · B005 made at the Nursery. PHL004 · B001 holds
    14 vessels.`"""
    parts = [_("Transfer saved.")]
    if made:
        parts.append(
            _("%(name)s made at the %(place)s.")
            % {"name": name_of(made[0]), "place": place_of(made[0])}
        )
    if destination is not None:
        parts.append(holds_now(destination))
    parts.append(holds_now(source))
    return " ".join(parts)


def holds_now(batch: Batch) -> str:
    return _("%(name)s holds %(held)s.") % {
        "name": name_of(batch),
        "held": count_text(batch),
    }
