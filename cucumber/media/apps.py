from django.apps import AppConfig


class MediaConfig(AppConfig):
    """Culture media recipes and their versions (U3.4a)."""

    name = "cucumber.media"
    label = "media"
    default_auto_field = "django.db.models.BigAutoField"
