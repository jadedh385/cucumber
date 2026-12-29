"""The words of the Subculture, Quarantine and Release pages (U1.5 design §5.3,
§5.4): the check step and the done messages. Presentation only; no rule lives
here.
"""

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from cucumber.batches.models import Batch, BatchOrigin
from cucumber.batches.pages import count_text, name_of
from cucumber.events.entries import Outcome
from cucumber.events.previews import SessionPreview
from cucumber.events.subculture import Session
from cucumber.references.fixed import count_words
from cucumber.references.models import Reason


def seq_of(batch: Batch) -> str:
    """`B004`, the batch's number without its plant."""
    return name_of(batch).rpartition(" · ")[2]


def parent_lines(parent: Batch, session: Session, preview: SessionPreview) -> list[str]:
    """What the session does to the parent; 0 taken is cuttings (U5.11 §5)."""
    name = name_of(parent)
    unit = parent.count_unit
    after = count_words(unit, preview.parent.after)
    if session.taken == 0:
        return [
            _("Cuttings from %(name)s: no units taken.") % {"name": name},
            _("%(name)s keeps its %(held)s.") % {"name": name, "held": after},
        ]
    taken = _("Subculture %(name)s: %(taken)s taken: %(used)d used") % {
        "name": name,
        "taken": count_words(unit, session.taken),
        "used": session.used,
    }
    if session.thrown:
        reason = Reason.objects.get(pk=session.thrown_reason).label
        taken += ", " + _("%(n)d thrown away (%(reason)s)") % {
            "n": session.thrown,
            "reason": reason,
        }
    if session.kept:
        taken += ", " + _("%(n)d kept") % {"n": session.kept}
    will_hold = _("%(name)s will hold %(after)s (now %(before)d).") % {
        "name": name,
        "after": after,
        "before": preview.parent.before,
    }
    return [f"{taken}.", will_hold]


def session_summary(parent: Batch, session: Session, preview: SessionPreview) -> str:
    """What the check step says a subculture will save (§5.3, AC14).

    The new batches' numbers are only a preview (F7): "from PHL004 · B004".
    """
    first = preview.children[0]
    new = ngettext(
        "%(n)d new batch from %(first)s, %(each)s each,"
        " %(container)s, %(medium)s, %(stage)s.",
        "%(n)d new batches from %(first)s, %(each)s each,"
        " %(container)s, %(medium)s, %(stage)s.",
        len(preview.children),
    ) % {
        "n": len(preview.children),
        "first": name_of(first),
        "each": count_words(session.count_unit, session.per_child),
        "container": first.container_type.label,
        "medium": session.media_code,
        "stage": session.stage_code,
    }
    lines = [
        *parent_lines(parent, session, preview),
        new,
    ]
    if preview.quarantined is not None:
        lines.append(
            ngettext(
                "%(held)s goes into quarantine as a new batch.",
                "%(held)s go into quarantine as a new batch.",
                preview.quarantined.live_count,
            )
            % {"held": count_text(preview.quarantined)}
        )
    return " ".join(lines)


def session_done(parent: Batch, made: list[Batch]) -> str:
    """The flash after a subculture (§5.3); `made` is every batch it made, in order."""
    children = [b for b in made if b.origin == BatchOrigin.SUBCULTURE]
    kept = [b for b in made if b.origin == BatchOrigin.QUARANTINE]
    numbers = name_of(children[0])
    if len(children) > 1:
        numbers += f"–{seq_of(children[-1])}"
    words = _("Subculture saved. %(numbers)s made") % {"numbers": numbers}
    if kept:
        words += _("; %(kept)s in quarantine") % {"kept": seq_of(kept[0])}
    holds = _("%(name)s holds %(held)s.") % {
        "name": name_of(parent),
        "held": count_text(parent),
    }
    return f"{words}. {holds}"


def quarantine_summary(batch: Batch, qty: int, outcome: Outcome) -> str:
    """What the check step says a Quarantine will do (§5.4)."""
    name = name_of(batch)
    moves = ngettext(
        "%(held)s moves from %(name)s into a new quarantined batch.",
        "%(held)s move from %(name)s into a new quarantined batch.",
        qty,
    ) % {"held": count_words(batch.count_unit, qty), "name": name}
    holds = _("%(name)s will hold %(held)s.") % {
        "name": name,
        "held": count_words(batch.count_unit, outcome.live_after),
    }
    return f"{moves} {holds}"


def quarantine_done(child: Batch) -> str:
    return _("%(name)s is in quarantine.") % {"name": name_of(child)}


def release_summary(batch: Batch) -> str:
    return _("%(name)s will no longer be in quarantine. Its count stays %(held)s.") % {
        "name": name_of(batch),
        "held": count_text(batch),
    }


def release_done(batch: Batch) -> str:
    return _("%(name)s released.") % {"name": name_of(batch)}
