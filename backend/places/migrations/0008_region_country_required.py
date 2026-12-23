import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("places", "0007_tajikistan")]

    operations = [
        migrations.AlterField(
            model_name="region", name="country",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="regions", to="places.country",
                verbose_name="страна",
            ),
        ),
    ]
