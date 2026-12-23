"""Заготовка для выхода в Узбекистан. Страна создаётся закрытой: туристы её не видят,
пока в админке не поставить галочку «открыта для туристов»."""

from django.core.management.base import BaseCommand
from django.db import transaction

from places.models import City, Country, Place, PlaceCategory, Region
from routes.models import Route, RouteStop

REGIONS = [
    ("uz-tashkent", "Ташкент и область", "Tashkent and region", "Тошканд ва вилоят"),
    ("uz-samarkand", "Самаркандская область", "Samarkand Region", "Вилояти Самарқанд"),
    ("uz-bukhara", "Бухарская область", "Bukhara Region", "Вилояти Бухоро"),
    ("uz-khorezm", "Хорезмская область", "Khorezm Region", "Вилояти Хоразм"),
    ("uz-karakalpakstan", "Каракалпакстан", "Karakalpakstan", "Қароқалпоқистон"),
    ("uz-kashkadarya", "Кашкадарьинская область", "Kashkadarya Region", "Вилояти Қашқадарё"),
    ("uz-fergana", "Ферганская область", "Fergana Region", "Вилояти Фарғона"),
]

CITIES = [
    ("tashkent", "Ташкент", "Tashkent", "Тошканд", 41.31111, 69.27972),
    ("samarkand", "Самарканд", "Samarkand", "Самарқанд", 39.65472, 66.97583),
    ("bukhara", "Бухара", "Bukhara", "Бухоро", 39.77472, 64.42861),
    ("khiva", "Хива", "Khiva", "Хева", 41.38139, 60.36111),
    ("nukus", "Нукус", "Nukus", "Нукус", 42.46472, 59.60222),
]

ANY = ["spring", "autumn"]
# категория, регион, широта, долгота, минуты, сезоны, названия, описания. Координаты — Wikidata.
PLACES = [
    ("historical", "uz-samarkand", 39.65472, 66.97556, 120, ANY,
     ("Регистан", "Registan", "Регистон"),
     ("Главная площадь старого Самарканда с тремя медресе: Улугбека, Шердор и Тилля-Кари.",
      "The main square of old Samarkand, framed by three madrasas: Ulugh Beg, Sher-Dor and Tilya-Kori.",
      "Майдони асосии Самарқанди қадим бо се мадраса: Улуғбек, Шердор ва Тиллокорӣ.")),
    ("historical", "uz-samarkand", 39.64833, 66.96889, 45, ANY,
     ("Гур-Эмир", "Gur-e-Amir", "Гӯри Амир"),
     ("Мавзолей Тимура и его потомков с ребристым голубым куполом.",
      "The mausoleum of Timur and his descendants, with a ribbed blue dome.",
      "Мақбараи Темур ва авлоди ӯ бо гунбази кабуди қабурғадор.")),
    ("religious", "uz-samarkand", 39.66262, 66.98788, 75, ANY,
     ("Шахи-Зинда", "Shah-i-Zinda", "Шоҳи Зинда"),
     ("Улица мавзолеев с изразцами XIV–XV веков. Действующее место паломничества.",
      "An avenue of mausoleums with 14th–15th-century tilework. It is still a place of pilgrimage.",
      "Кӯчаи мақбараҳо бо кошинҳои асрҳои XIV–XV. То ҳол зиёратгоҳ аст.")),
    ("religious", "uz-samarkand", 39.66056, 66.97972, 45, ANY,
     ("Мечеть Биби-Ханым", "Bibi-Khanym Mosque", "Масҷиди Бибихонум"),
     ("Огромная соборная мечеть, построенная при Тимуре. Рядом шумит Сиабский базар.",
      "A vast congregational mosque built under Timur, next to the busy Siab Bazaar.",
      "Масҷиди бузурги ҷомеъ, ки дар аҳди Темур сохта шудааст. Дар паҳлуяш бозори Сиёб.")),
    ("historical", "uz-samarkand", 39.67472, 67.00556, 45, ANY,
     ("Обсерватория Улугбека", "Ulugh Beg Observatory", "Расадхонаи Улуғбек"),
     ("Остатки обсерватории XV века: сохранилась подземная часть гигантского угломера.",
      "Remains of a 15th-century observatory, including the underground part of its giant sextant.",
      "Боқимондаи расадхонаи асри XV: қисми зеризаминии асбоби бузурги кунҷсанҷ маҳфуз мондааст.")),
    ("historical", "uz-bukhara", 39.77778, 64.41028, 75, ANY,
     ("Арк — крепость Бухары", "Ark of Bukhara", "Арки Бухоро"),
     ("Крепость бухарских правителей, внутри работает музей.",
      "The citadel of Bukhara's rulers, with a museum inside.",
      "Қалъаи ҳокимони Бухоро, дар дохилаш осорхона кор мекунад.")),
    ("historical", "uz-bukhara", 39.77600, 64.41424, 60, ANY,
     ("Пои-Калян", "Po-i-Kalyan", "Пои Калон"),
     ("Ансамбль с минаретом Калян, мечетью и медресе Мири-Араб.",
      "An ensemble of the Kalyan Minaret, a mosque and the Mir-i-Arab Madrasa.",
      "Маҷмааи манораи Калон, масҷид ва мадрасаи Мири Араб.")),
    ("culture", "uz-bukhara", 39.77308, 64.42024, 45, ANY,
     ("Ляби-Хауз", "Lyab-i Hauz", "Лаби Ҳавз"),
     ("Площадь вокруг старинного пруда, где удобно отдохнуть и пообедать.",
      "A square around a historic pool, a good spot to rest and have lunch.",
      "Майдон дар гирди ҳавзи қадима, ҷои хуб барои истироҳат ва хӯроки нисфирӯзӣ.")),
    ("historical", "uz-bukhara", 39.77701, 64.40058, 30, ANY,
     ("Мавзолей Саманидов", "Samanid Mausoleum", "Мақбараи Сомониён"),
     ("Кирпичный мавзолей X века, один из старейших памятников Средней Азии.",
      "A 10th-century brick mausoleum, one of the oldest monuments in Central Asia.",
      "Мақбараи хиштии асри X, яке аз қадимтарин ёдгориҳои Осиёи Миёна.")),
    ("historical", "uz-khorezm", 41.37772, 60.35948, 240, ANY,
     ("Ичан-Кала в Хиве", "Itchan Kala, Khiva", "Ичан-қалъаи Хева"),
     ("Старый город внутри крепостных стен: медресе, минареты и узкие улицы. Объект Всемирного наследия.",
      "The walled old town of madrasas, minarets and narrow lanes. A World Heritage Site.",
      "Шаҳри қадим дар дохили деворҳо: мадрасаҳо, манораҳо ва кӯчаҳои танг. Мероси ҷаҳонӣ.")),
    ("historical", "uz-kashkadarya", 39.06078, 66.82948, 60, ANY,
     ("Дворец Ак-Сарай в Шахрисабзе", "Ak-Saray Palace, Shahrisabz", "Қасри Оқсарой дар Шаҳрисабз"),
     ("Руины огромного портала дворца Тимура в его родном городе.",
      "The ruined gateway of Timur's enormous palace in his home town.",
      "Харобаи пештоқи бузурги қасри Темур дар зодгоҳи ӯ.")),
    ("culture", "uz-tashkent", 41.32667, 69.23500, 75, [],
     ("Базар Чорсу", "Chorsu Bazaar", "Бозори Чорсу"),
     ("Большой рынок под голубым куполом в старой части Ташкента.",
      "A large market under a blue dome in Tashkent's old town.",
      "Бозори калон зери гунбази кабуд дар қисми қадимаи Тошканд.")),
    ("nature", "uz-tashkent", 41.63750, 70.03333, 180, ["spring", "summer", "autumn"],
     ("Чарвакское водохранилище", "Lake Charvak", "Обанбори Чорвоқ"),
     ("Бирюзовая вода среди гор недалеко от Ташкента, летом здесь купаются.",
      "Turquoise water among the mountains near Tashkent, popular for swimming in summer.",
      "Оби фирӯзаранг байни кӯҳҳо дар наздикии Тошканд, тобистон оббозӣ мекунанд.")),
    ("culture", "uz-karakalpakstan", 42.46563, 59.61356, 120, [],
     ("Музей Савицкого в Нукусе", "Savitsky Museum, Nukus", "Осорхонаи Савитский дар Нукус"),
     ("Музей искусств с известной коллекцией русского авангарда.",
      "An art museum known for its collection of Russian avant-garde.",
      "Осорхонаи санъат бо маҷмӯаи машҳури авангарди рус.")),
    ("nature", "uz-karakalpakstan", 43.76667, 59.03333, 90, ANY,
     ("Муйнак и Аральское море", "Moynaq and the Aral Sea", "Мӯйноқ ва баҳри Арал"),
     ("Бывший порт: ржавые корабли стоят в пустыне там, где раньше было Аральское море.",
      "A former port where rusting ships stand in the desert left by the Aral Sea.",
      "Бандари собиқ: киштиҳои зангзада дар биёбоне, ки пештар баҳри Арал буд.")),
    ("historical", "uz-fergana", 40.53833, 70.93750, 60, ANY,
     ("Дворец Худояр-хана в Коканде", "Palace of Khudayar Khan, Kokand", "Қасри Худоёрхон дар Хӯқанд"),
     ("Дворец кокандского хана с ярким изразцовым фасадом.",
      "The Kokand khan's palace with a brightly tiled façade.",
      "Қасри хони Хӯқанд бо намои рангоранги кошинӣ.")),
]

ROUTE = {
    "names": ("Самарканд, Бухара и Хива", "Samarkand, Bukhara and Khiva", "Самарқанд, Бухоро ва Хева"),
    "descriptions": (
        "Шесть дней по трём древним городам. Дорога из Бухары в Хиву занимает почти целый день.",
        "Six days in three ancient cities. The road from Bukhara to Khiva takes most of a day.",
        "Шаш рӯз дар се шаҳри қадима. Роҳ аз Бухоро то Хева қариб як рӯзро мегирад.",
    ),
    "days": {
        1: ["Регистан", "Гур-Эмир"],
        2: ["Мечеть Биби-Ханым", "Шахи-Зинда", "Обсерватория Улугбека"],
        3: ["Ляби-Хауз"],
        4: ["Мавзолей Саманидов", "Арк — крепость Бухары", "Пои-Калян"],
        6: ["Ичан-Кала в Хиве"],
    },
}


def in_languages(field, values):
    return dict(zip((f"{field}_ru", f"{field}_en", f"{field}_tg"), values))


class Command(BaseCommand):
    help = "Готовит Узбекистан: области, города, 16 мест и маршрут. Страна остаётся закрытой."

    @transaction.atomic
    def handle(self, *args, **options):
        country, _ = Country.objects.get_or_create(code="uz", defaults={
            **in_languages("name", ("Узбекистан", "Uzbekistan", "Ӯзбекистон")),
            **in_languages("currency", ("сум", "som", "сӯм")),
            "emergency_phone": "112", "ambulance_phone": "103", "police_phone": "102", "fire_phone": "101",
            "phone_prefix": "+998", "is_active": False, "position": 1,
        })
        for position, (code, *names, lat, lng) in enumerate(CITIES):
            City.objects.get_or_create(code=code, defaults={
                "country": country, **in_languages("name", names),
                "latitude": lat, "longitude": lng, "position": position,
            })
        regions = {}
        for position, (code, *names) in enumerate(REGIONS):
            regions[code], _ = Region.objects.get_or_create(
                code=code, defaults={"country": country, **in_languages("name", names), "position": position},
            )
        categories = {c.code: c for c in PlaceCategory.objects.all()}
        missing = {row[0] for row in PLACES} - set(categories)
        if missing:
            self.stderr.write("Сначала выполните seed_tajikistan: он создаёт категории мест.")
            return
        created_places = 0
        for category, region, lat, lng, minutes, seasons, names, descriptions in PLACES:
            _, created = Place.objects.get_or_create(
                name_ru=names[0], region=regions[region],
                defaults={
                    **in_languages("name", names), **in_languages("description", descriptions),
                    "category": categories[category], "latitude": lat, "longitude": lng,
                    "visit_minutes": minutes, "recommended_seasons": seasons,
                    "access_difficulty": Place.AccessDifficulty.EASY_WALK,
                    "moderation_status": Place.ModerationStatus.PUBLISHED,
                },
            )
            created_places += created
        self._create_route(regions["uz-samarkand"], country)
        state = "открыта" if country.is_active else "закрыта, включите её в админке: Страны → Узбекистан"
        self.stdout.write(self.style.SUCCESS(f"Новых мест: {created_places}. Страна {state}."))

    def _create_route(self, region, country):
        route, created = Route.objects.get_or_create(name_ru=ROUTE["names"][0], defaults={
            **in_languages("name", ROUTE["names"]), **in_languages("description", ROUTE["descriptions"]),
            "region": region, "duration_days": max(ROUTE["days"]),
            "moderation_status": Route.ModerationStatus.PUBLISHED,
        })
        if not created:
            return
        for day, names in ROUTE["days"].items():
            for order, name in enumerate(names):
                place = Place.objects.filter(name_ru=name, region__country=country).first()
                RouteStop.objects.create(route=route, place=place, day=day, order=order, minutes=place.visit_minutes)
