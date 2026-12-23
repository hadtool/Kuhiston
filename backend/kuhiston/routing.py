"""Маршруты по дорогам и тропам через OSRM (PROJECT.md раздел 6, п. 3).

Запросы идут через серверный прокси: фронтенд не зависит от CORS и ключей.
Если сервис недоступен, считаем по прямой с поправкой на горные дороги и
честно помечаем ответ ``source: fallback``.

Важно: демо-сервер router.project-osrm.org собран только для автомобиля и
игнорирует профиль в URL — «пешком» он отдаёт время машины. Поэтому пеший и
велосипедный профили идут на серверы FOSSGIS, где графы раздельные.
Любой адрес можно заменить своим OSRM через переменные окружения.
"""

import hashlib
import json
import os
import urllib.request
from urllib.error import HTTPError

from django.core.cache import cache

from .geo import haversine_km

OSRM_URLS = {
    "driving": os.environ.get("OSRM_DRIVING_URL", "https://router.project-osrm.org"),
    "foot": os.environ.get("OSRM_FOOT_URL", "https://routing.openstreetmap.de/routed-foot"),
    "bike": os.environ.get("OSRM_BIKE_URL", "https://routing.openstreetmap.de/routed-bike"),
}
# Запасной сервер для машины: те же данные OSM и те же времена.
OSRM_DRIVING_BACKUP = os.environ.get("OSRM_DRIVING_BACKUP_URL", "https://routing.openstreetmap.de/routed-car")
PROFILES = set(OSRM_URLS)
USER_AGENT = os.environ.get("HTTP_USER_AGENT_OUTBOUND", "django-travel-map/1.0")
TIMEOUT = 6  # сек
CACHE_SECONDS = 60 * 60 * 24 * 7
DOWN_SECONDS = 60  # столько не трогаем сервер, который не ответил

# Дороги в горах заметно длиннее прямой линии.
FALLBACK_FACTOR = {"driving": 1.4, "foot": 1.3, "bike": 1.35}
FALLBACK_SPEED_KMH = {"driving": 45, "foot": 4.5, "bike": 14}


# OSRM не знает про границы и визы: из Бохтара в Хорог он ведёт через Афганистан,
# а с Восточного Памира в Согд — через Киргизию. Внутри страны дорога на Памир
# одна, поэтому маршрут между зонами обязан пройти через эти города.
KALAIKHUMB = (38.4586, 70.7975)
KHOROG = (37.4909, 71.5489)
# На трассе Куляб — Калаи-Хумб в OSM есть 600 м с пометкой «ремонт». OSRM считает
# её непроезжей и уводит на афганский берег Пянджа. Ведём до ремонта и после него
# по таджикской дороге, а сам разрыв соединяем напрямую.
WORKS_SOUTH = (38.0445, 70.3645)
WORKS_NORTH = (38.0560, 70.3665)
# Узбекистан: в Ферганскую долину внутри страны ведёт только перевал Камчик, то есть
# дорога через Ташкент. Напрямую из Самарканда OSRM едет через Таджикистан.
TASHKENT = (41.2200, 69.2700)
GATEWAYS = [WORKS_SOUTH, WORKS_NORTH, KALAIKHUMB, KHOROG, TASHKENT]

# Серпантины, гравий и броды: на Памире OSRM обещает заметно меньше, чем выходит
# на деле. Коэффициент — осторожная оценка, а не измерение (см. DECISIONS.md).
PAMIR_SLOWDOWN = 1.3


def _zone(point):
    """0 — запад страны, 1 — от Калаи-Хумба до Хорога, 2 — Вахан и Восточный Памир."""
    lat, lng = point
    if (lng > 71.9 and lat < 39.4) or (lat < 37.45 and lng > 71.4):
        return 2
    return 1 if lng > 70.79 and lat < 38.75 else 0


def _in_fergana_valley(point):
    return 40.2 < point[0] < 41.6 and 70.65 < point[1] < 73.3


def _in_tashkent_region(point):
    return point[0] > 40.8 and point[1] > 68.9


def _via(start, end):
    """Точки, через которые обязана пройти дорога внутри страны."""
    if _in_fergana_valley(start) != _in_fergana_valley(end):
        outside = end if _in_fergana_valley(start) else start
        return [] if _in_tashkent_region(outside) else [TASHKENT]
    a, b = _zone(start), _zone(end)
    if a > b:
        return _via(end, start)[::-1]
    via = [KALAIKHUMB, KHOROG][a:b]
    if a == 0 and b > 0 and start[0] < 38.3:  # с юга едут вдоль Пянджа, с севера — через Рашт
        via = [WORKS_SOUTH, WORKS_NORTH, *via]
    return via


def _is_works(start, end):
    return {start, end} == {WORKS_SOUTH, WORKS_NORTH}


def _road_minutes(minutes, start, end, profile="driving"):
    if profile == "driving" and _zone(start) and _zone(end):
        return minutes * PAMIR_SLOWDOWN
    return minutes


def _get_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def _osrm(service, points, profile, query):
    """Запрос к OSRM с кэшем и запасным сервером. Бросает исключение, если не ответил ни один."""
    coords = ";".join(f"{lng:.5f},{lat:.5f}" for lat, lng in points)
    path = f"{service}/v1/{profile}/{coords}?{query}"
    key = "osrm:" + hashlib.sha256(path.encode()).hexdigest()
    data = cache.get(key)
    if data is not None:
        return data
    servers = [OSRM_URLS[profile]] + ([OSRM_DRIVING_BACKUP] if profile == "driving" and OSRM_DRIVING_BACKUP else [])
    error = ConnectionError("no routing server available")
    for server in servers:
        if cache.get(f"osrm-down:{server}"):
            continue
        try:
            data = _get_json(f"{server}/{path}")
        except (OSError, ValueError) as failure:  # сеть, таймаут, не JSON
            if isinstance(failure, HTTPError) and failure.code == 400:
                raise  # сервер работает, просто к этой точке нет дороги
            cache.set(f"osrm-down:{server}", True, DOWN_SECONDS)
            error = failure
            continue
        if data.get("code") != "Ok":
            raise ValueError(data.get("code", "empty"))
        cache.set(key, data, CACHE_SECONDS)
        return data
    raise error


def estimate(start, end, profile="driving"):
    """Грубая оценка (км, минуты) по прямой — когда OSRM недоступен."""
    km = haversine_km(*start, *end) * FALLBACK_FACTOR[profile]
    return km, _road_minutes(km / FALLBACK_SPEED_KMH[profile] * 60, start, end, profile)


def _clean_profile(profile):
    return profile if profile in PROFILES else "driving"


def _osrm_legs(points, profile):
    route = _osrm("route", points, profile, "overview=false&steps=true&geometries=geojson")["routes"][0]
    legs = []
    for leg, start, end in zip(route["legs"], points, points[1:]):
        coordinates = []
        for step in leg["steps"]:
            for point in step["geometry"]["coordinates"]:
                if not coordinates or coordinates[-1] != point:
                    coordinates.append(point)
        legs.append((leg["distance"] / 1000, _road_minutes(leg["duration"] / 60, start, end, profile), coordinates))
    return legs


def _straight_legs(points, profile):
    return [
        (*estimate(start, end, profile), [[start[1], start[0]], [end[1], end[0]]])
        for start, end in zip(points, points[1:])
    ]


def route_path(points, profile="driving"):
    """Маршрут через все точки по порядку, с геометрией каждого отрезка.

    points — [(lat, lng), ...], минимум две. Не бросает исключений:
    {source, profile, distance_km, duration_min, legs: [{distance_km, duration_min, coordinates}]}
    """
    profile = _clean_profile(profile)
    # Добавляем точки, без которых маршрут ушёл бы за границу, и помним,
    # к какому исходному отрезку относится каждый кусок.
    expanded, owner = [points[0]], []
    for index, (start, end) in enumerate(zip(points, points[1:])):
        for point in [*_via(start, end), end]:
            expanded.append(point)
            owner.append(index)
    try:
        pieces, source = _osrm_legs(expanded, profile), "osrm"
        for index, pair in enumerate(zip(expanded, expanded[1:])):
            if _is_works(*pair):
                pieces[index] = _straight_legs(pair, profile)[0]
    except Exception:  # сеть, таймаут, неожиданный ответ — всё ведёт к одному фолбэку
        pieces, source = _straight_legs(expanded, profile), "fallback"

    legs = [{"distance_km": 0, "duration_min": 0, "coordinates": []} for _ in points[1:]]
    for index, (km, minutes, coordinates) in zip(owner, pieces):
        legs[index]["distance_km"] += km
        legs[index]["duration_min"] += minutes
        legs[index]["coordinates"] += coordinates
    result = {
        "source": source,
        "profile": profile,
        "distance_km": round(sum(leg["distance_km"] for leg in legs), 1),
        "duration_min": round(sum(leg["duration_min"] for leg in legs)),
        "legs": legs,
    }
    for leg in legs:
        leg["distance_km"], leg["duration_min"] = round(leg["distance_km"], 1), round(leg["duration_min"])
    return result


def osrm_route(start, end, profile="driving"):
    """Маршрут между двумя точками (lat, lng) в формате /api/route/navigation/."""
    path = route_path([start, end], profile)
    return {
        "distance_km": path["distance_km"],
        "duration_min": path["duration_min"],
        "geometry": {"type": "LineString", "coordinates": path["legs"][0]["coordinates"]},
        "source": path["source"],
        "profile": path["profile"],
    }


def travel_matrix(points):
    """Матрицы (км, минуты) на автомобиле между всеми точками + источник данных."""
    size = len(points)
    nodes = [*points, *GATEWAYS]
    try:
        table = _osrm("table", nodes, "driving", "annotations=duration,distance")
        durations, distances = table["durations"], table["distances"]
        source = "osrm"
    except Exception:
        durations = distances = None
        source = "fallback"

    def direct(i, j):
        if i == j:
            return 0.0, 0.0
        if _is_works(nodes[i], nodes[j]):
            return estimate(nodes[i], nodes[j])
        if durations and durations[i][j] is not None and distances[i][j] is not None:
            return distances[i][j] / 1000, _road_minutes(durations[i][j] / 60, nodes[i], nodes[j])
        return estimate(nodes[i], nodes[j])

    km = [[0.0] * size for _ in range(size)]
    minutes = [[0.0] * size for _ in range(size)]
    for i in range(size):
        for j in range(size):
            stops = [i, *(size + GATEWAYS.index(city) for city in _via(points[i], points[j])), j]
            for a, b in zip(stops, stops[1:]):
                leg_km, leg_minutes = direct(a, b)
                km[i][j] += leg_km
                minutes[i][j] += leg_minutes
    return km, minutes, source
