from django.db import migrations

from kuhiston.geo import NEAR_BORDER_KM, km_to_afghanistan


def mark(apps, schema_editor):
    """Места, добавленные раньше автоматической отметки."""
    Place = apps.get_model("places", "Place")
    near = [
        place.pk for place in Place.objects.filter(near_border=False, region__country__code="tj")
        if km_to_afghanistan(float(place.latitude), float(place.longitude)) < NEAR_BORDER_KM
    ]
    Place.objects.filter(pk__in=near).update(near_border=True)


class Migration(migrations.Migration):
    dependencies = [("places", "0013_one_language")]
    operations = [migrations.RunPython(mark, migrations.RunPython.noop)]
