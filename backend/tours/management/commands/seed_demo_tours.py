"""Выдуманные турагентства, чтобы посмотреть, как выглядит раздел «Туры».

Работает только при DEBUG. На страницах у них метка «Пример», а заявку отправить нельзя.
Убрать: manage.py seed_demo_tours --clear
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from places.models import City, Place
from tours.models import Agency, ModerationStatus, Tour

AGENCIES = [
    {
        "name": "Памирский ветер", "city": "khorog",
        "ru": "Выдуманное агентство для показа. Возит небольшие группы по Памирскому тракту.",
        "en": "A made-up agency for demonstration. Small groups along the Pamir Highway.",
        "tg": "Агентии бофташуда барои намоиш. Гурӯҳҳои хурд бо роҳи Помир.",
        "tours": [
            {
                "names": ("Памирский тракт за 7 дней", "Pamir Highway in 7 days", "Роҳи Помир дар 7 рӯз"),
                "days": 7, "price": 890, "currency": "USD", "group": 6, "places": ["отанический сад", "Каракуль", "Мургаб", "Ак-Байтал"],
                "programme": (
                    "День 1. Душанбе — Калаи-Хумб.\nДень 2. Калаи-Хумб — Хорог.\nДень 3. Хорог, ботанический сад.\nДни 4–6. Озёра и перевалы Восточного Памира.\nДень 7. Дорога в Ош или обратно в Хорог.",
                    "Day 1. Dushanbe to Kalai-Khumb.\nDay 2. Kalai-Khumb to Khorog.\nDay 3. Khorog and its botanical garden.\nDays 4–6. Lakes and passes of the Eastern Pamirs.\nDay 7. On to Osh or back to Khorog.",
                    "Рӯзи 1. Душанбе — Қалъаи Хумб.\nРӯзи 2. Қалъаи Хумб — Хоруғ.\nРӯзи 3. Хоруғ, боғи ботаникӣ.\nРӯзҳои 4–6. Кӯлҳо ва ағбаҳои Помири Шарқӣ.\nРӯзи 7. Роҳ ба Ош ё бозгашт ба Хоруғ.",
                ),
                "dates": [30, 60, 90],
            },
        ],
    },
    {
        "name": "Семь озёр Трэвел", "city": "panjakent",
        "ru": "Выдуманное агентство для показа. Короткие поездки из Пенджикента.",
        "en": "A made-up agency for demonstration. Short trips from Panjakent.",
        "tg": "Агентии бофташуда барои намоиш. Сафарҳои кӯтоҳ аз Панҷакент.",
        "tours": [
            {
                "names": ("Маргузорские озёра за один день", "Seven Lakes in one day", "Кӯлҳои Марғузор дар як рӯз"),
                "days": 1, "price": 400, "currency": "", "group": 4, "places": ["Маргузор"],
                "programme": (
                    "Утром выезд из Пенджикента, семь озёр одно за другим, обед в кишлаке, вечером обратно.",
                    "Leave Panjakent in the morning, see the seven lakes one after another, lunch in a village, back in the evening.",
                    "Субҳ аз Панҷакент, ҳафт кӯл паси ҳам, хӯроки нисфирӯзӣ дар деҳа, шом бозгашт.",
                ),
                "dates": [14, 21, 28],
            },
        ],
    },
    {
        "name": "Душанбе Тур Пример", "city": "dushanbe",
        "ru": "Выдуманное агентство для показа. Поездки выходного дня.",
        "en": "A made-up agency for demonstration. Weekend trips.",
        "tg": "Агентии бофташуда барои намоиш. Сафарҳои рӯзҳои истироҳат.",
        "tours": [
            {
                "names": ("Искандеркуль и водопад, 2 дня", "Iskanderkul and the waterfall, 2 days", "Искандаркӯл ва шаршара, 2 рӯз"),
                "days": 2, "price": 950, "currency": "", "group": 8, "places": ["Искандеркуль"],
                "programme": (
                    "День 1. Душанбе — Искандеркуль, прогулка к водопаду, ночь у озера.\nДень 2. Берег озера и дорога обратно.",
                    "Day 1. Dushanbe to Iskanderkul, a walk to the waterfall, night by the lake.\nDay 2. The lake shore and the way back.",
                    "Рӯзи 1. Душанбе — Искандаркӯл, сайр то шаршара, шаб дар назди кӯл.\nРӯзи 2. Соҳили кӯл ва роҳи бозгашт.",
                ),
                "dates": [10, 24],
            },
            {
                "names": ("Гиссарская крепость, полдня", "Hisor Fortress, half a day", "Қалъаи Ҳисор, ним рӯз"),
                "days": 1, "price": 200, "currency": "", "group": 8, "places": ["Гиссар"],
                "programme": (
                    "Выезд из центра Душанбе, крепость, старая медресе и музей, к обеду обратно.",
                    "Start in central Dushanbe, see the fortress, the old madrasa and the museum, back by lunch.",
                    "Аз маркази Душанбе, қалъа, мадрасаи кӯҳна ва осорхона, то нисфирӯзӣ бозгашт.",
                ),
                "dates": [],
            },
        ],
    },
]
INCLUDED = (
    "Входит: машина с водителем и гид.\nНе входит: еда, ночлег и входные билеты.",
    "Included: car with driver and a guide.\nNot included: meals, accommodation and entrance fees.",
    "Дохил аст: мошин бо ронанда ва роҳбалад.\nДохил нест: хӯрок, хобгоҳ ва чиптаҳои даромад.",
)


def _by_language(field, texts):
    return {f"{field}_{code}": text for code, text in zip(("ru", "en", "tg"), texts)}


class Command(BaseCommand):
    help = "Добавляет или убирает выдуманные турагентства. Только для разработки."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="убрать все примеры")

    @transaction.atomic
    def handle(self, *args, clear=False, **options):
        if not clear and not settings.DEBUG:
            raise CommandError("Примеры нельзя добавлять на настоящий сайт.")
        Agency.objects.filter(is_demo=True).delete()
        if clear:
            self.stdout.write("Примеры убраны.")
            return
        cities = {city.code: city for city in City.objects.all()}
        for data in AGENCIES:
            city = cities.get(data["city"]) or next(iter(cities.values()), None)
            if not city:
                raise CommandError("Сначала выполните seed_tajikistan.")
            agency = Agency.objects.create(
                name=data["name"], city=city, is_demo=True, moderation_status=ModerationStatus.PUBLISHED,
                **_by_language("description", (data["ru"], data["en"], data["tg"])),
            )
            for item in data["tours"]:
                tour = Tour.objects.create(
                    agency=agency, days=item["days"], price=item["price"], currency=item["currency"], group_max=item["group"],
                    moderation_status=ModerationStatus.PUBLISHED, languages="Русский, English",
                    **_by_language("name", item["names"]), **_by_language("description", item["programme"]),
                    **_by_language("included", INCLUDED),
                )
                for word in item["places"]:
                    tour.places.add(*Place.objects.published().filter(name_ru__icontains=word)[:1])
                for days in item["dates"]:
                    tour.departures.create(start_date=timezone.localdate() + timedelta(days=days), seats=item["group"])
        self.stdout.write(f"Добавлено примеров: {len(AGENCIES)}.")
