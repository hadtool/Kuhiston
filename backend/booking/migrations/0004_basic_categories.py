from django.db import migrations

CATEGORIES = [
    ("guest_house", "Гостевой дом", "Guest house", "Хонаи меҳмон", 0),
    ("hotel", "Отель", "Hotel", "Меҳмонхона", 1),
    ("guide", "Гид", "Guide", "Роҳбалад", 2),
    ("transport", "Транспорт с водителем", "Car with driver", "Нақлиёт бо ронанда", 3),
    ("restaurant", "Ресторан", "Restaurant", "Тарабхона", 4),
]


def create(apps, schema_editor):
    category = apps.get_model("booking", "BookingCategory")
    for code, ru, en, tg, position in CATEGORIES:
        category.objects.get_or_create(
            code=code, defaults={"name_ru": ru, "name_en": en, "name_tg": tg, "position": position},
        )


class Migration(migrations.Migration):
    dependencies = [("booking", "0003_owner_listings")]
    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
