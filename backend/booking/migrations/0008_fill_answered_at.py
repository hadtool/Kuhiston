from django.db import migrations
from django.db.models import F


def fill(apps, schema_editor):
    """У старых заявок нет времени ответа, а от него зависит право на отзыв."""
    apps.get_model("booking", "BookingRequest").objects.filter(
        status__in=["confirmed", "rejected"], answered_at=None,
    ).update(answered_at=F("updated_at"))


class Migration(migrations.Migration):
    dependencies = [("booking", "0007_thumbs")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
