from django.apps import AppConfig


class ReservationsConfig(AppConfig):
    """Plants promised to an order before it is packed (U5.7)."""

    name = "cucumber.reservations"
    label = "reservations"
    default_auto_field = "django.db.models.BigAutoField"
