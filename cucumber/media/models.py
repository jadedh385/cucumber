"""Media recipes as numbered, append-only versions (U3.4a design §3.1).

A version is a row in `media_recipe_versions`; its rows (components, amounts,
units) are in `media_recipe_lines`. Neither is ever changed or deleted: the
database refuses it, even for the table owner. The rules that keep the numbers
in order and the lines in their own version are triggers, made by migration
0001, not here.
"""

from django.conf import settings
from django.db import models
from django.db.models import CheckConstraint, F, Q, UniqueConstraint
from django.db.models.functions import Length, Trim
from django.db.models.lookups import Exact, LessThanOrEqual

from cucumber.core.expressions import TransactionNow
from cucumber.references.models import MediaCode, MediaComponent, MediaUnit

BASE_MEDIUM_MAX = 100
REASON_MAX = 500
NOTE_MAX = 1000
AMOUNT_MAX = 999999
PH_MAX = 14


class MediaRecipeVersion(models.Model):
    """One saved recipe of a media code. `version_no` is 1, 2, 3 per code."""

    id = models.BigAutoField(primary_key=True)
    media_code = models.ForeignKey(
        MediaCode,
        on_delete=models.PROTECT,
        db_column="media_code",
        db_index=False,  # the unique (media_code, version_no) leads with it
    )
    version_no = models.IntegerField()
    base_medium = models.TextField(db_default="")
    target_ph = models.DecimalField(max_digits=3, decimal_places=1, null=True)
    note = models.TextField(db_default="")
    reason = models.TextField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        db_column="created_by",
    )
    created_at = models.DateTimeField(
        db_default=TransactionNow()
    )  # now(), not the statement

    class Meta:
        db_table = "media_recipe_versions"
        constraints = [
            UniqueConstraint(
                fields=["media_code", "version_no"],
                name="media_recipe_versions_number_unique",
            ),
            CheckConstraint(
                condition=Q(version_no__gte=1),
                name="media_recipe_versions_version_no_valid",
            ),
            CheckConstraint(
                condition=Q(target_ph__isnull=True)
                | Q(target_ph__gte=0, target_ph__lte=PH_MAX),
                name="media_recipe_versions_target_ph_valid",
            ),
            CheckConstraint(
                condition=Q(
                    Exact(F("base_medium"), Trim("base_medium")),
                    LessThanOrEqual(Length("base_medium"), BASE_MEDIUM_MAX),
                ),
                name="media_recipe_versions_base_medium_valid",
            ),
            CheckConstraint(
                condition=Q(
                    Exact(F("reason"), Trim("reason")),
                    ~Q(reason=""),
                    LessThanOrEqual(Length("reason"), REASON_MAX),
                ),
                name="media_recipe_versions_reason_valid",
            ),
            CheckConstraint(
                condition=Q(LessThanOrEqual(Length("note"), NOTE_MAX)),
                name="media_recipe_versions_note_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.media_code_id} v{self.version_no}"


class MediaRecipeLine(models.Model):
    """One row of a version: a component, an amount and a unit, in the order typed."""

    id = models.BigAutoField(primary_key=True)
    version = models.ForeignKey(
        MediaRecipeVersion,
        on_delete=models.PROTECT,
        db_column="version_id",
        db_index=False,  # the unique (version_id, component) leads with it
    )
    position = models.SmallIntegerField()
    component = models.ForeignKey(
        MediaComponent, on_delete=models.PROTECT, db_column="component"
    )
    amount = models.DecimalField(max_digits=12, decimal_places=4)
    unit = models.ForeignKey(MediaUnit, on_delete=models.PROTECT, db_column="unit")

    class Meta:
        db_table = "media_recipe_lines"
        constraints = [
            UniqueConstraint(
                fields=["version", "component"],
                name="media_recipe_lines_component_unique",
            ),
            UniqueConstraint(
                fields=["version", "position"],
                name="media_recipe_lines_position_unique",
            ),
            CheckConstraint(
                condition=Q(amount__gt=0, amount__lte=AMOUNT_MAX),
                name="media_recipe_lines_amount_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.version_id} · {self.component_id}"
