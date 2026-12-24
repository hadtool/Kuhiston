"""Общая карта: одна сводка на всех, одинаковая для каждого посетителя."""

from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, F, OuterRef, Q, Subquery
from django.utils import timezone

from places.models import Place, Region

from .models import Checkin

MIN_PEOPLE = 5  # меньше не показываем: по одной отметке можно выследить человека
STEPS = (1000, 500, 250, 100, 50, 25, 10, MIN_PEOPLE)
REFRESH = 300
# (через сколько показываем, сколько держим). На Памире людей мало, поэтому дольше и только областью.
USUAL = (timedelta(hours=1), timedelta(hours=6))
REMOTE = (timedelta(hours=24), timedelta(hours=48))


def rounded(count):
    """«25+» вместо точного числа: иначе по разнице видно, когда отметился ещё один человек."""
    return next(f"{step}+" for step in STEPS if count >= step)


def _window(window, now):
    delay, life = window
    return Q(created_at__lte=now - delay, created_at__gt=now - life)


def _names(obj):
    return {code: obj.get_name(code) for code, _ in settings.LANGUAGES}


def _latest(condition):
    """Последняя подходящая отметка каждого человека: один человек считается один раз."""
    # Дорогу у границы на карту не выносим вовсе: туда туристам нельзя.
    allowed = Checkin.objects.filter(
        condition, is_public=True, user__is_active=True, place__near_border=False,
        place__moderation_status=Place.ModerationStatus.PUBLISHED, place__region__country__is_active=True,
    )
    newest = allowed.filter(user=OuterRef("user")).order_by("-created_at", "-pk").values("pk")[:1]
    return allowed.filter(pk=Subquery(newest))


def _count(checkins, field):
    rows = checkins.values(key=F(field)).annotate(n=Count("user", distinct=True)).filter(n__gte=MIN_PEOPLE)
    return {row["key"]: row["n"] for row in rows}


def _center(region):
    points = [place.get_coordinates() for place in region.places.published()]
    return [round(sum(axis) / len(points), 2) for axis in zip(*points)]


def build(now=None):
    now = now or timezone.now()
    usual = _latest(_window(USUAL, now) & Q(place__region__needs_permit=False))
    remote = _latest(_window(REMOTE, now) & Q(place__region__needs_permit=True))
    in_places = _count(usual, "place")
    in_regions = {**_count(usual, "place__region"), **_count(remote, "place__region")}
    places = Place.objects.select_related("region__country").in_bulk(in_places)
    regions = Region.objects.in_bulk(in_regions)
    return {
        "updated": now.isoformat(timespec="minutes"),
        "places": [
            {"id": pk, "names": _names(places[pk]), "point": [round(x, 3) for x in places[pk].get_coordinates()], "people": rounded(n)}
            for pk, n in sorted(in_places.items(), key=lambda row: -row[1])
        ],
        "regions": [
            {"names": _names(regions[pk]), "point": _center(regions[pk]), "people": rounded(n), "yesterday": regions[pk].needs_permit}
            for pk, n in sorted(in_regions.items(), key=lambda row: -row[1])
        ],
    }


def example():
    """Как карта выглядит с людьми. Только на компьютере разработчика и с пометкой."""
    places = Place.objects.published().filter(near_border=False, region__needs_permit=False, region__country__code="tj")
    places = list(places.select_related("region").order_by("longitude"))
    places = places[::max(len(places) // 6, 1)][:6]
    regions = {place.region for place in places}
    return {
        "updated": timezone.now().isoformat(timespec="minutes"), "example": True,
        "places": [
            {"id": p.pk, "names": _names(p), "point": [round(x, 3) for x in p.get_coordinates()], "people": f"{n}+"}
            for p, n in zip(places, (100, 50, 25, 10, 5, 5))
        ],
        "regions": [{"names": _names(r), "point": _center(r), "people": "100+", "yesterday": False} for r in regions],
    }


def current():
    """Сводка из кэша. Пересчитывает её один запрос, остальные в это время получают прошлую."""
    data = cache.get("live:feed")
    if data and not cache.add("live:turn", 1, REFRESH):
        return data
    data = build()
    if settings.DEBUG and not data["regions"]:
        data = example()
    cache.set("live:feed", data, None)
    cache.add("live:turn", 1, REFRESH)
    return data
