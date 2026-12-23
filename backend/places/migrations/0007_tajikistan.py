from django.db import migrations

CITIES = [
    ("dushanbe", "Душанбе", "Dushanbe", "Душанбе", 38.5598, 68.7870, 820),
    ("khujand", "Худжанд", "Khujand", "Хуҷанд", 40.2833, 69.6333, 338),
    ("panjakent", "Пенджикент", "Panjakent", "Панҷакент", 39.4952, 67.6093, 990),
    ("bokhtar", "Бохтар", "Bokhtar", "Бохтар", 37.8364, 68.7803, 431),
    ("kulob", "Куляб", "Kulob", "Кӯлоб", 37.9146, 69.7845, 612),
    ("khorog", "Хорог", "Khorog", "Хоруғ", 37.4909, 71.5489, 2089),
]


def fill(apps, schema_editor):
    """До этой версии приложение знало одну страну — все регионы таджикские."""
    country, _ = apps.get_model("places", "Country").objects.get_or_create(code="tj", defaults={
        "name_ru": "Таджикистан", "name_en": "Tajikistan", "name_tg": "Тоҷикистон",
        "currency_ru": "сомони", "currency_en": "somoni", "currency_tg": "сомонӣ",
        "emergency_phone": "112", "ambulance_phone": "103", "police_phone": "102", "fire_phone": "101",
        "phone_prefix": "+992", "is_active": True, "position": 0,
    })
    city_model = apps.get_model("places", "City")
    for position, (code, ru, en, tg, lat, lng, elevation) in enumerate(CITIES):
        city_model.objects.get_or_create(code=code, defaults={
            "country": country, "name_ru": ru, "name_en": en, "name_tg": tg,
            "latitude": lat, "longitude": lng, "elevation_m": elevation, "position": position,
        })
    region = apps.get_model("places", "Region")
    region.objects.filter(country=None).update(country=country)
    region.objects.filter(code="gbao").update(needs_permit=True)


class Migration(migrations.Migration):
    dependencies = [("places", "0006_countries")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
