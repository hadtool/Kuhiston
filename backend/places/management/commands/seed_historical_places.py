from django.core.management.base import BaseCommand

from places.models import Country, Place, PlaceCategory, Region

# Высота (м) и время на посещение (мин).
DETAILS = {
    "Крепость Гиссар": (747, 90), "Саразм": (920, 60), "Древний Пенджикент": (1038, 90),
    "Худжандская крепость": (333, 75), "Крепость Ямчун": (3142, 60), "Крепость Каахка": (2587, 45),
    "Аджина-Теппа": (435, 45), "Мавзолей Мир Саида Али Хамадони": (609, 60),
    "Мечеть Ходжа Якуба": (842, 30), "Крепость Хулбук": (477, 75),
}

# В первой версии эти точки стояли не там (Хулбук — почти в 40 км от крепости).
# Исправляем, только если координаты до сих пор старые: правки людей не трогаем.
WRONG_COORDINATES = {
    "Мечеть Ходжа Якуба": ("38.576000", "68.790000"),
    "Крепость Каахка": ("36.732200", "71.609300"),
    "Аджина-Теппа": ("37.864328", "68.941847"),
    "Крепость Хулбук": ("37.647300", "69.963700"),
    "Мавзолей Мир Саида Али Хамадони": ("37.914000", "69.784000"),
    "Худжандская крепость": ("40.285400", "69.621600"),
}


class Command(BaseCommand):
    help = "Добавляет десять исторических мест Таджикистана и чинит старые неверные координаты."

    def handle(self, *args, **options):
        category, _ = PlaceCategory.objects.get_or_create(
            code="historical",
            defaults={
                "name_ru": "Историческое", "name_en": "Historical", "name_tg": "Таърихӣ", "position": 1,
            },
        )
        country = Country.objects.get(code="tj")  # создаёт миграция
        regions = {}
        for code, ru, en, tg, position in [
            ("dushanbe", "Душанбе", "Dushanbe", "Душанбе", 1),
            ("sugd", "Согдийская область", "Sughd Region", "Вилояти Суғд", 2),
            ("khatlon", "Хатлонская область", "Khatlon Region", "Вилояти Хатлон", 3),
            ("gbao", "Горно-Бадахшанская автономная область", "Gorno-Badakhshan", "Вилояти Мухтори Кӯҳистони Бадахшон", 4),
            ("rrp", "Районы республиканского подчинения", "Districts of Republican Subordination", "Ноҳияҳои тобеи ҷумҳурӣ", 5),
        ]:
            regions[code], _ = Region.objects.get_or_create(
                code=code,
                defaults={
                    "name_ru": ru, "name_en": en, "name_tg": tg, "position": position,
                    "country": country, "needs_permit": code == "gbao",
                },
            )

        places = [
            ("Крепость Гиссар", "Hisor Fortress", "Қалъаи Ҳисор", "Историческая крепость и музейный комплекс к западу от Душанбе.", "Historic fortress and museum complex west of Dushanbe.", "Қалъаи таърихӣ ва маҷмааи осорхонаӣ дар ғарби Душанбе.", "rrp", 38.483728, 68.593611, "09:00–18:00", "20", "easy_walk", ["spring", "autumn"]),
            ("Саразм", "Sarazm", "Саразм", "Памятник древнего поселения бронзового века у Пенджикента.", "Bronze Age settlement monument near Panjakent.", "Ёдгории шаҳраки асри биринҷӣ дар назди Панҷакент.", "sugd", 39.508600, 67.454200, "09:00–17:00", "30", "easy_walk", ["spring", "summer", "autumn"]),
            ("Древний Пенджикент", "Ancient Panjakent", "Панҷакенти қадим", "Археологический городище согдийского периода с руинами храмов и домов.", "Sogdian archaeological site with ruins of temples and homes.", "Ёдгории бостонии суғдӣ бо харобаҳои маъбадҳо ва хонаҳо.", "sugd", 39.485500, 67.617800, "09:00–18:00", "30", "easy_walk", ["spring", "autumn"]),
            ("Худжандская крепость", "Khujand Fortress", "Қалъаи Хуҷанд", "Крепость в историческом центре Худжанда рядом с музеем.", "Fortress in Khujand's historic centre beside the museum.", "Қалъа дар маркази таърихии Хуҷанд дар паҳлуи осорхона.", "sugd", 40.286090, 69.616690, "09:00–17:00", "20", "easy_walk", ["spring", "autumn"]),
            ("Крепость Ямчун", "Yamchun Fortress", "Қалъаи Ямчун", "Руины древней крепости над Ваханской долиной.", "Ruins of an ancient fortress above the Wakhan Valley.", "Харобаҳои қалъаи бостонӣ болои водии Вахон.", "gbao", 36.969680, 72.260920, "Круглосуточно", None, "need_offroad", ["summer", "autumn"]),
            ("Крепость Каахка", "Kahkaha Fortress", "Қалъаи Қаҳқаҳа", "Памирская крепость у Ишкашима, связанная с легендами о богатыре Сиявуше.", "Pamir fortress near Ishkashim, associated with legends of Siyavush.", "Қалъаи Помир дар назди Ишкошим, вобаста ба ривоятҳои Сиёвуш.", "gbao", 36.680000, 71.755500, "Круглосуточно", None, "need_offroad", ["summer", "autumn"]),
            ("Аджина-Теппа", "Ajina-Teppa", "Аҷинатеппа", "Буддийский монастырский комплекс VII–VIII веков в Вахшской долине.", "Seventh- to eighth-century Buddhist monastery complex in the Vakhsh Valley.", "Маҷмааи дайри буддоии асрҳои VII–VIII дар водии Вахш.", "khatlon", 37.797890, 68.854450, "09:00–17:00", "20", "easy_walk", ["spring", "autumn"]),
            ("Мавзолей Мир Саида Али Хамадони", "Mausoleum of Mir Sayyid Ali Hamadani", "Мақбараи Мир Саид Алии Ҳамадонӣ", "Мавзолей средневекового поэта и мыслителя в Кулябе.", "Mausoleum of the medieval poet and scholar in Kulob.", "Мақбараи шоир ва донишманди асримиёнагӣ дар Кӯлоб.", "khatlon", 37.917890, 69.784990, "08:00–18:00", None, "easy_walk", ["spring", "autumn"]),
            ("Мечеть Ходжа Якуба", "Khoja Yakub Mosque", "Масҷиди Хоҷа Яъқуб", "Историческая мечеть и медресе в старой части Душанбе.", "Historic mosque and madrasa in old Dushanbe.", "Масҷид ва мадрасаи таърихӣ дар қисми кӯҳнаи Душанбе.", "dushanbe", 38.587850, 68.784000, "08:00–18:00", None, "easy_walk", ["spring", "autumn"]),
            ("Крепость Хулбук", "Hulbuk Fortress", "Қалъаи Ҳулбук", "Столица средневекового Хутталя и археологический музей-заповедник.", "Medieval capital of Khuttal and an archaeological museum reserve.", "Пойтахти асримиёнагии Хуттал ва осорхона-мамнӯъгоҳи бостоншиносӣ.", "khatlon", 37.777780, 69.556730, "09:00–17:00", "30", "easy_walk", ["spring", "autumn"]),
        ]
        for name_ru, name_en, name_tg, desc_ru, desc_en, desc_tg, region, lat, lng, hours, fee, difficulty, seasons in places:
            elevation, visit_minutes = DETAILS[name_ru]
            place, created = Place.objects.get_or_create(
                name_ru=name_ru,
                defaults={
                    "name_en": name_en, "name_tg": name_tg,
                    "description_ru": desc_ru, "description_en": desc_en, "description_tg": desc_tg,
                    "category": category, "region": regions[region], "latitude": lat, "longitude": lng,
                    "elevation_m": elevation, "visit_minutes": visit_minutes,
                    "opening_hours": hours, "entrance_fee": fee, "access_difficulty": difficulty,
                    "recommended_seasons": seasons, "moderation_status": Place.ModerationStatus.PUBLISHED,
                },
            )
            if created:
                self.stdout.write(f"Создано: {name_ru}")
                continue
            changed = []
            if place.elevation_m is None:
                place.elevation_m, place.visit_minutes = elevation, visit_minutes
                changed += ["elevation_m", "visit_minutes"]
            if (f"{place.latitude:.6f}", f"{place.longitude:.6f}") == WRONG_COORDINATES.get(name_ru):
                place.latitude, place.longitude = lat, lng
                changed += ["latitude", "longitude"]
            if changed:
                place.save(update_fields=[*changed, "updated_at"])
                self.stdout.write(f"Исправлено: {name_ru} ({', '.join(changed)})")
