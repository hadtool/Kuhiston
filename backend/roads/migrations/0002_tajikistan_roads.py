from django.db import migrations

ROADS = [
    ("Душанбе — Айни — Худжанд", "Dushanbe – Ayni – Khujand", "Душанбе — Айнӣ — Хуҷанд"),
    ("Айни — Пенджикент", "Ayni – Panjakent", "Айнӣ — Панҷакент"),
    ("Подъезд к озеру Искандеркуль", "Road to Iskanderkul Lake", "Роҳ ба кӯли Искандаркӯл"),
    ("Пенджикент — Семь озёр", "Panjakent – Seven Lakes", "Панҷакент — Ҳафткӯл"),
    ("Душанбе — Куляб — Калаи-Хумб", "Dushanbe – Kulob – Qalai Khumb", "Душанбе — Кӯлоб — Қалъаи Хумб"),
    ("Душанбе — Тавильдара — Калаи-Хумб", "Dushanbe – Tavildara – Qalai Khumb", "Душанбе — Тавилдара — Қалъаи Хумб"),
    ("Калаи-Хумб — Рушан — Хорог", "Qalai Khumb – Rushan – Khorog", "Қалъаи Хумб — Рӯшон — Хоруғ"),
    ("Рушан — Бартангская долина", "Rushan – Bartang Valley", "Рӯшон — водии Бартанг"),
    ("Хорог — Ишкашим — Лангар (Вахан)", "Khorog – Ishkashim – Langar (Wakhan)", "Хоруғ — Ишкошим — Лангар (Вахон)"),
    ("Хорог — Аличур — Мургаб", "Khorog – Alichur – Murghab", "Хоруғ — Аличур — Мурғоб"),
    ("Мургаб — Ак-Байтал — Каракуль", "Murghab – Ak-Baital – Karakul", "Мурғоб — Оқбайтал — Қарокӯл"),
]


def create(apps, schema_editor):
    country = apps.get_model("places", "Country").objects.get(code="tj")
    segment = apps.get_model("roads", "RoadSegment")
    for position, (ru, en, tg) in enumerate(ROADS):
        segment.objects.get_or_create(
            country=country, name_ru=ru, defaults={"name_en": en, "name_tg": tg, "position": position},
        )


class Migration(migrations.Migration):
    dependencies = [("roads", "0001_initial"), ("places", "0007_tajikistan")]
    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
