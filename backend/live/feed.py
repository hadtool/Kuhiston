"""Общая карта: одна сводка на всех, одинаковая для каждого посетителя."""

from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Avg, Count, F, OuterRef, Q, Subquery
from django.utils import timezone

from places.models import Place, Region

from .models import Checkin

MIN_PEOPLE = 5  # меньше не показываем: по одной отметке можно выследить человека
STEPS = (1000, 500, 250, 100, 50, 25, 10, MIN_PEOPLE)
REFRESH = 300
TRUST_AFTER = timedelta(days=3)  # только что созданные аккаунты не считаем: ими легко набрать «пять человек»


def rounded(count):
    """«25+» вместо точного числа: иначе по разнице видно, когда отметился ещё один человек."""
    return next(f"{step}+" for step in STEPS if count >= step)


def _names(obj):
    return {code: obj.get_name(code) for code, _ in settings.LANGUAGES}


def _latest(now):
    """Последняя видимая отметка каждого человека: один человек считается один раз."""
    # Дорогу у границы на карту не выносим вовсе: туда туристам нельзя.
    allowed = Checkin.objects.filter(
        is_public=True, visible_from__lte=now, visible_until__gt=now,
        user__is_active=True, user__date_joined__lte=now - TRUST_AFTER, place__near_border=False,
        place__moderation_status=Place.ModerationStatus.PUBLISHED, place__region__country__is_active=True,
    )
    newest = allowed.filter(user=OuterRef("user")).order_by("-created_at", "-pk").values("pk")[:1]
    return allowed.filter(pk=Subquery(newest))


def _count(checkins, field):
    rows = checkins.values(key=F(field)).annotate(n=Count("user", distinct=True)).filter(n__gte=MIN_PEOPLE)
    return {row["key"]: row["n"] for row in rows}


def _order(row):
    """По округлённому числу, потом по номеру: порядок не должен выдавать точное количество."""
    pk, people = row
    return -int(rounded(people)[:-1]), pk


def _regions(ids):
    """Области с центром по их местам."""
    shown = Q(places__moderation_status=Place.ModerationStatus.PUBLISHED)
    return Region.objects.annotate(
        lat=Avg("places__latitude", filter=shown), lng=Avg("places__longitude", filter=shown),
    ).in_bulk(ids)


def _center(region):
    return [round(float(region.lat), 2), round(float(region.lng), 2)]


def build(now=None):
    now = now or timezone.now()
    marks = _latest(now)
    in_places = _count(marks.filter(place__region__needs_permit=False), "place")
    in_regions = _count(marks, "place__region")
    places = Place.objects.select_related("region__country").in_bulk(in_places)
    regions = _regions(in_regions)
    return {
        "updated": now.isoformat(timespec="minutes"),
        "places": [
            {"id": pk, "names": _names(places[pk]), "point": [round(x, 3) for x in places[pk].get_coordinates()], "people": rounded(n)}
            for pk, n in sorted(in_places.items(), key=_order)
        ],
        "regions": [
            {"names": _names(regions[pk]), "point": _center(regions[pk]), "people": rounded(n), "yesterday": regions[pk].needs_permit}
            for pk, n in sorted(in_regions.items(), key=_order)
        ],
    }


def example():
    """Как карта выглядит с людьми. Только на компьютере разработчика и с пометкой."""
    places = Place.objects.published().filter(near_border=False, region__needs_permit=False, region__country__code="tj")
    places = list(places.select_related("region").order_by("longitude"))
    places = places[::max(len(places) // 6, 1)][:6]
    regions = _regions({place.region_id for place in places}).values()
    return {
        "updated": timezone.now().isoformat(timespec="minutes"), "example": True,
        "places": [
            {"id": p.pk, "names": _names(p), "point": [round(x, 3) for x in p.get_coordinates()], "people": f"{n}+"}
            for p, n in zip(places, (100, 50, 25, 10, 5, 5))
        ],
        "regions": [{"names": _names(r), "point": _center(r), "people": "100+", "yesterday": False} for r in regions],
    }


def current():
    """(сводка, сколько секунд её хранить). Пересчитывает один запрос, остальные получают прошлую."""
    data = cache.get("live:feed")
    if not cache.add("live:turn", 1, REFRESH):
        # Прошлой сводки нет только сразу после запуска: отвечаем пустой и просим зайти чуть позже.
        return (data, REFRESH) if data else ({"updated": timezone.now().isoformat(), "places": [], "regions": []}, 5)
    data = build()
    if settings.DEBUG and not data["regions"]:
        data = example()
    cache.set("live:feed", data, None)
    return data, REFRESH
