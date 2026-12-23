"""Страницы готовых маршрутов: открываются по ссылке, находятся в поиске, печатаются."""

from itertools import groupby

from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404, render

from places.models import Place

from .models import Route, RouteStop


def _published():
    visible = Q(stops__place__moderation_status=Place.ModerationStatus.PUBLISHED)
    stops = RouteStop.objects.filter(
        place__moderation_status=Place.ModerationStatus.PUBLISHED,
    ).select_related("place__category", "place__region").prefetch_related("place__photos")
    return (
        Route.objects.filter(moderation_status=Route.ModerationStatus.PUBLISHED)
        .annotate(visible_stops=Count("stops", filter=visible))
        .filter(visible_stops__gt=0)
        .prefetch_related(Prefetch("stops", queryset=stops, to_attr="open_stops"))
    )


def route_list(request):
    return render(request, "routes/list.html", {"routes": _published()})


def route_detail(request, pk):
    route = get_object_or_404(_published(), pk=pk)
    stops = route.open_stops
    language = request.LANGUAGE_CODE
    first = stops[0].place
    return render(request, "routes/detail.html", {
        "route": route,
        "name": route.get_name(language),
        "description": route.get_description(language),
        "days": [(day, list(group)) for day, group in groupby(stops, key=lambda stop: stop.day)],
        "first": first,
        "place_ids": ",".join(str(stop.place_id) for stop in stops),
        "top": max((s.place.elevation_m for s in stops if s.place.elevation_m), default=None),
        "needs_permit": any(s.place.region.code == "gbao" for s in stops),
        "needs_offroad": any(s.place.access_difficulty == Place.AccessDifficulty.NEED_OFFROAD for s in stops),
        "json_ld": {
            "@context": "https://schema.org", "@type": "TouristTrip",
            "name": route.get_name(language), "description": route.get_description(language),
            "url": request.build_absolute_uri(request.path),
            "itinerary": {"@type": "ItemList", "itemListElement": [
                {"@type": "ListItem", "position": number, "item": stop.place.json_ld(language, request)}
                for number, stop in enumerate(stops, start=1)
            ]},
        },
    })
