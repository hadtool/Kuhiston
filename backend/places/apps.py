from django.apps import AppConfig


class PlacesConfig(AppConfig):
    name = 'places'

    def ready(self):
        from .images import limit_formats

        limit_formats()
