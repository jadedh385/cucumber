"""Reservations and their releases (U5.7 design §3): append-only and audited.

The database gives each `id` from `events_id_seq`, so reservations, releases
and sales have one order (F1).
"""

from django.conf import settings
from django.db import models
from django.db.models import CheckConstraint, F, Q
from django.db.models.functions import Length, Trim
from django.db.models.lookups import Exact, GreaterThanOrEqual, LessThanOrEqual

from cucumber.core.expressions import TransactionNow
from cucumber.events.models import Operation
from cucumber.plants.models import Plant
from cucumber.references.models import SaleChannel

ORDER_ID_MAX_LENGTH = 60  # as events.order_id


class ReleaseReason(models.TextChoices):
    CANCELLED = "cancelled"
    REDUCED = "reduced"


class Reservation(models.Model):
    id = models.BigAutoField(primary_key=True)
    operation = models.ForeignKey(Operation, on_delete=models.PROTECT, related_name="+")
    plant = models.ForeignKey(Plant, on_delete=models.PROTECT, related_name="+")
    quantity = models.IntegerField()
    sale_channel = models.ForeignKey(
        SaleChannel,
        on_delete=models.PROTECT,
        db_column="sale_channel",
        db_index=False,
        related_name="+",
    )
    order_id = models.TextField()
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        db_column="recorded_by",
        related_name="+",
    )
    recorded_at = models.DateTimeField(db_default=TransactionNow())

    class Meta:
        db_table = "reservations"
        constraints = [
            CheckConstraint(
                condition=Q(quantity__gt=0), name="reservation_quantity_valid"
            ),
            CheckConstraint(
                condition=Q(
                    Exact(F("order_id"), Trim("order_id")),
                    GreaterThanOrEqual(Length("order_id"), 1),
                    LessThanOrEqual(Length("order_id"), ORDER_ID_MAX_LENGTH),
                ),
                name="reservation_order_id_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.order_id} reserved {self.quantity}"


class ReservationRelease(models.Model):
    id = models.BigAutoField(primary_key=True)
    operation = models.ForeignKey(Operation, on_delete=models.PROTECT, related_name="+")
    reservation = models.ForeignKey(
        Reservation, on_delete=models.PROTECT, related_name="+"
    )
    quantity = models.IntegerField()
    reason = models.TextField(choices=ReleaseReason)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        db_column="recorded_by",
        related_name="+",
    )
    recorded_at = models.DateTimeField(db_default=TransactionNow())

    class Meta:
        db_table = "reservation_releases"
        constraints = [
            CheckConstraint(condition=Q(quantity__gt=0), name="release_quantity_valid"),
            CheckConstraint(
                condition=Q(reason__in=ReleaseReason.values),
                name="release_reason_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} released"
