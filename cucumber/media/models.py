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
COMMENT_BODY_MAX = 2000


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
    # U3.4b AC19: the Bangkok date it is in use from. Its window check is SQL
    # in `media 0002`; the in-order trigger fills a missing date.
    in_use_from = models.DateField()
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
            # The target of the comments' (version, code) link (U3.4b §3.2).
            UniqueConstraint(
                fields=["id", "media_code"],
                name="media_recipe_versions_id_code_unique",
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


class MediaComment(models.Model):
    """A comment on a medium (U3.4b §3.2). The database sets its version and
    time; it is never changed or deleted."""

    id = models.BigAutoField(primary_key=True)
    media_code = models.ForeignKey(
        MediaCode,
        on_delete=models.PROTECT,
        db_column="media_code",
        db_index=False,  # the newest-first index leads with it
        related_name="+",
    )
    version = models.ForeignKey(
        MediaRecipeVersion,
        on_delete=models.PROTECT,
        null=True,  # the code had no recipe yet
        db_column="version_id",
        db_index=False,
        related_name="+",
    )
    body = models.TextField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        db_column="created_by",
        related_name="+",
    )
    created_at = models.DateTimeField(db_default=TransactionNow())

    class Meta:
        db_table = "media_comments"
        indexes = [
            models.Index(fields=["media_code", "-id"], name="media_comments_newest")
        ]
        constraints = [
            # Not blank, no space or newline at either end, 2000 at most.
            CheckConstraint(
                condition=Q(
                    ~Q(body=""),
                    Exact(F("body"), Trim("body")),
                    ~Q(body__regex=r"^[\t\r\n]|[\t\r\n]$"),
                    LessThanOrEqual(Length("body"), COMMENT_BODY_MAX),
                ),
                name="media_comments_body_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.media_code_id} comment {self.id}"
