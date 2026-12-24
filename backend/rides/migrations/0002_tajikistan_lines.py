from django.db import migrations

# Только направления. Цен здесь нет: их пишут пассажиры.
LINES = [
    ("Душанбе — Худжанд", "Dushanbe – Khujand", "Душанбе — Хуҷанд"),
    ("Душанбе — Пенджикент", "Dushanbe – Panjakent", "Душанбе — Панҷакент"),
    ("Душанбе — Хорог", "Dushanbe – Khorog", "Душанбе — Хоруғ"),
    ("Душанбе — Куляб", "Dushanbe – Kulob", "Душанбе — Кӯлоб"),
    ("Душанбе — Бохтар", "Dushanbe – Bokhtar", "Душанбе — Бохтар"),
    ("Худжанд — Истаравшан", "Khujand – Istaravshan", "Хуҷанд — Истаравшан"),
    ("Худжанд — Пенджикент", "Khujand – Panjakent", "Хуҷанд — Панҷакент"),
    ("Хорог — Ишкашим", "Khorog – Ishkashim", "Хоруғ — Ишкошим"),
    ("Хорог — Мургаб", "Khorog – Murghab", "Хоруғ — Мурғоб"),
]


def fill(apps, schema_editor):
    country = apps.get_model("places", "Country").objects.filter(code="tj").first()
    if not country:
        return
    for position, (ru, en, tg) in enumerate(LINES):
        apps.get_model("rides", "RideLine").objects.get_or_create(
            country=country, name_ru=ru, defaults={"name_en": en, "name_tg": tg, "position": position},
        )


class Migration(migrations.Migration):
    dependencies = [("rides", "0001_initial"), ("places", "0007_tajikistan")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
