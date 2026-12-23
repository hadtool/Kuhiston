"""Сезоны были русскими словами ("весна") и показывались так на всех языках."""

from django.db import migrations

WORDS = {"весна": "spring", "лето": "summer", "осень": "autumn", "зима": "winter"}
CODES = {code: word for word, code in WORDS.items()}


def _translate(apps, table):
    Place = apps.get_model("places", "Place")
    for place in Place.objects.exclude(recommended_seasons=[]).iterator():
        seasons = place.recommended_seasons
        if isinstance(seasons, list):
            place.recommended_seasons = [table.get(str(s).strip().lower(), s) for s in seasons]
            place.save(update_fields=["recommended_seasons"])


def forwards(apps, schema_editor):
    _translate(apps, WORDS)


def backwards(apps, schema_editor):
    _translate(apps, CODES)


class Migration(migrations.Migration):
    dependencies = [("places", "0004_place_elevation_visit_time")]
    operations = [migrations.RunPython(forwards, backwards)]
