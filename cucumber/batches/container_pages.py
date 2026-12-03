"""The words of the Change container page and the batch page's list (U1.11 §5, §6).

Presentation only: the rules are in `container.py`.
"""

from django.utils.translation import gettext as _

from cucumber.batches.container import ContainerChanged
from cucumber.batches.models import Batch
from cucumber.batches.pages import count_text, name_of, status_text, when_text, who_text
from cucumber.core.kit import Column, Empty, Row, Table


def now_text(batch: Batch) -> str:
    """`Now: Jar 250 ml · 8 vessels · Open`."""
    return _("Now: %(container)s · %(held)s · %(status)s") % {
        "container": batch.container_type.label,
        "held": count_text(batch),
        "status": status_text(batch),
    }


def summary_text(batch: Batch, new_label: str, estimate: int | None, note: str) -> str:
    """The check step: what will change, and why."""
    words = _("Change %(name)s from %(old)s to %(new)s.") % {
        "name": name_of(batch),
        "old": batch.container_type.label,
        "new": new_label,
    }
    if estimate is not None and estimate != batch.plants_per_vessel:
        words += " " + _("Plants per vessel: about %(old)s → %(new)d.") % {
            "old": batch.plants_per_vessel or "—",
            "new": estimate,
        }
    return words + " " + _("Why: %(note)s") % {"note": note.strip()}


def done_text(batch: Batch, new_label: str) -> str:
    return _("%(name)s is now in %(new)s.") % {"name": name_of(batch), "new": new_label}


def _change_text(change: ContainerChanged) -> str:
    # A label is missing only if the code left the list some other way.
    words = (
        f"{change.old_label or change.old_code} → {change.new_label or change.new_code}"
    )
    if change.new_estimate is not None:
        words += " · " + _("about %(old)s → %(new)s each") % {
            "old": change.old_estimate or "—",
            "new": change.new_estimate,
        }
    return words


def changes_table(changes: list[ContainerChanged]) -> Table:
    """The batch page's "Container changes", newest first."""
    rows = tuple(
        Row(
            cells=(
                when_text(change.at),
                who_text(change.actor) if change.actor else _("System"),
                _change_text(change),
                change.note or _("(no reason recorded)"),
            ),
            href="",
        )
        for change in changes
    )
    columns = (
        Column(_("When"), is_main=True),
        Column(_("Who")),
        Column(_("Change")),
        Column(_("Why")),
    )
    return Table(columns=columns, rows=rows, empty=Empty(""))
