"""What the pages say about reservations (U5.7 design §4, §5). Words only."""

from collections.abc import Iterable
from dataclasses import dataclass

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from cucumber.accounts.permissions import Permission, may, standing
from cucumber.batches.availability import ReservedOrder, SellableDetail, sellable_detail
from cucumber.core.dates import BANGKOK, day_words
from cucumber.plants.models import Plant, PlantStatus
from cucumber.references.fixed import CountUnit, count_words
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items
from cucumber.reservations.ledger import is_on

CLOSED = (PlantStatus.RETIRED, PlantStatus.VOIDED)


@dataclass(frozen=True)
class Line:
    plant: str
    plant_url: str
    amount: str
    short: str
    order: str
    since: str
    release_url: str


@dataclass(frozen=True)
class Section:
    lines: tuple[Line, ...]
    reserve_url: str = ""


def may_reserve(user: User) -> bool:
    return may(standing(user).role, Permission.RESERVE)


def order_words(channel: str, order_id: str) -> str:
    return _("%(channel)s, order %(order)s") % {"channel": channel, "order": order_id}


def plants_text(qty: int, is_estimate: bool = False) -> str:
    return count_words(CountUnit.PLANT, qty, is_estimate)


def lines(
    found: Iterable[ReservedOrder], labels: dict[int, str], *, can_release: bool
) -> tuple[Line, ...]:
    channels = all_items(ListName.SALE_CHANNELS)
    return tuple(
        Line(
            labels.get(each.order.plant_id, ""),
            reverse("plant", args=[each.order.plant_id]),
            plants_text(each.order.quantity, each.order.is_estimate),
            _("Short by %(n)d") % {"n": each.short} if each.short else "",
            order_words(channels[each.order.channel].label, each.order.order_id),
            _("Since %(day)s")
            % {"day": day_words(each.order.since.astimezone(BANGKOK).date())},
            reverse("reservation_release", args=[each.order.reservation_id])
            if can_release
            else "",
        )
        for each in found
    )


def plant_section(user: User, plant: Plant, found: SellableDetail) -> Section | None:
    if not is_on():
        return None
    can = may_reserve(user)
    url = reverse("plant_reserve", args=[plant.pk])
    return Section(
        lines(found.orders, {}, can_release=can),
        url if can and plant.status not in CLOSED else "",
    )


def sale_section(user: User, plant_id: int) -> Section | None:
    if not is_on():
        return None
    found = sellable_detail(user, [plant_id])[plant_id]
    return Section(lines(found.orders, {}, can_release=False))


def reserve_summary(plant: str, qty: int, order: str) -> str:
    words = ngettext(
        "%(held)s of %(plant)s will be reserved (%(order)s).",
        "%(held)s of %(plant)s will be reserved (%(order)s).",
        qty,
    )
    return words % {"held": plants_text(qty), "plant": plant, "order": order}


def short_warning(free: int, short: int) -> str:
    if not short:
        return ""
    return _("Only %(n)d free: this order will be short by %(m)d.") % {
        "n": free,
        "m": short,
    }


def reserved_text(plant: str, qty: int, order_id: str) -> str:
    return _("%(held)s reserved on %(plant)s for order %(order)s.") % {
        "held": plants_text(qty),
        "plant": plant,
        "order": order_id,
    }


def release_summary(qty: int, order: str, left: int) -> str:
    return _("%(held)s will be released from %(order)s. %(left)d stay reserved.") % {
        "held": plants_text(qty),
        "order": order,
        "left": left,
    }


def released_text(qty: int, order_id: str) -> str:
    return _("%(held)s released from order %(order)s.") % {
        "held": plants_text(qty),
        "order": order_id,
    }
