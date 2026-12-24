"""Общие заготовки для тестов."""

from django.test import TestCase
from django.utils import translation

from places.models import Country, Place, PlaceCategory, Region


def make_place(name="Крепость", lat=38.5, lng=68.8, *, category="historical", region="sugd", country="tj", **extra):
    category, _ = PlaceCategory.objects.get_or_create(
        code=category, defaults={"name_ru": category, "name_en": category, "name_tg": category},
    )
    region, _ = Region.objects.get_or_create(
        code=region, defaults={
            "name_ru": region, "name_en": region, "name_tg": region,
            "country": Country.objects.get(code=country), "needs_permit": region == "gbao",
        },
    )
    return Place.objects.create(**{
        "name_ru": name, "name_en": f"{name} en", "name_tg": f"{name} tg",
        "latitude": lat, "longitude": lng, "category": category, "region": region,
        "moderation_status": Place.ModerationStatus.PUBLISHED, **extra,
    })


class LanguageTestCase(TestCase):
    """Язык запроса остаётся в потоке: начинаем с русского и не сбиваем соседние тесты."""

    def setUp(self):
        translation.activate("ru")
        self.addCleanup(translation.deactivate)
