from django.apps import AppConfig


class V2ImportConfig(AppConfig):
    """The one-time V.2 history import (U1.10a); no models. Deleted after U1.10b."""

    name = "cucumber.v2import"
    label = "v2import"
