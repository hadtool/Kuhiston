import django.db.models.deletion
from django.db import migrations, models


def names(max_length):
    return [
        (f"name_{code}", models.CharField(max_length=max_length, verbose_name=f"название ({code})"))
        for code in ("ru", "en", "tg")
    ]


class Migration(migrations.Migration):
    dependencies = [("places", "0005_season_codes")]

    operations = [
        migrations.CreateModel(
            name="Country",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.SlugField(max_length=2, unique=True, verbose_name="код (ISO)")),
                *names(80),
                ("currency_ru", models.CharField(max_length=20, verbose_name="валюта (ru)")),
                ("currency_en", models.CharField(max_length=20, verbose_name="валюта (en)")),
                ("currency_tg", models.CharField(max_length=20, verbose_name="валюта (tg)")),
                ("emergency_phone", models.CharField(max_length=10, verbose_name="единый номер помощи")),
                ("ambulance_phone", models.CharField(max_length=10, verbose_name="скорая")),
                ("police_phone", models.CharField(max_length=10, verbose_name="милиция")),
                ("fire_phone", models.CharField(max_length=10, verbose_name="пожарные")),
                ("phone_prefix", models.CharField(max_length=4, verbose_name="телефонный код")),
                ("is_active", models.BooleanField(
                    default=False, verbose_name="открыта для туристов",
                    help_text="Пока выключено, места, маршруты и объявления страны не видны нигде.",
                )),
                ("position", models.PositiveSmallIntegerField(default=0, verbose_name="порядок сортировки")),
            ],
            options={"verbose_name": "страна", "verbose_name_plural": "страны", "ordering": ["position", "name_ru"]},
        ),
        migrations.CreateModel(
            name="City",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.SlugField(max_length=40, unique=True, verbose_name="код")),
                *names(80),
                ("latitude", models.DecimalField(decimal_places=6, max_digits=9, verbose_name="широта")),
                ("longitude", models.DecimalField(decimal_places=6, max_digits=9, verbose_name="долгота")),
                ("elevation_m", models.SmallIntegerField(blank=True, null=True, verbose_name="высота, м")),
                ("position", models.PositiveSmallIntegerField(default=0, verbose_name="порядок сортировки")),
                ("country", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="cities", to="places.country",
                    verbose_name="страна",
                )),
            ],
            options={
                "verbose_name": "город старта", "verbose_name_plural": "города старта",
                "ordering": ["country__position", "position", "name_ru"],
            },
        ),
        migrations.AddField(
            model_name="region", name="needs_permit",
            field=models.BooleanField(default=False, verbose_name="иностранцам нужен пропуск"),
        ),
        # Обязательным поле станет в 0008, когда у всех регионов уже будет страна.
        migrations.AddField(
            model_name="region", name="country",
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.PROTECT, related_name="regions", to="places.country",
                verbose_name="страна",
            ),
        ),
        migrations.AlterModelOptions(
            name="region",
            options={
                "ordering": ["country__position", "position", "name_ru"],
                "verbose_name": "регион", "verbose_name_plural": "регионы",
            },
        ),
        migrations.AlterField(
            model_name="place", name="entrance_fee",
            field=models.DecimalField(
                blank=True, decimal_places=2, max_digits=10, null=True, verbose_name="входная цена, в валюте страны",
            ),
        ),
    ]
