"""Гео-помощники: расстояния и безопасный разбор координат из запроса."""

import functools
import itertools
import json
import math
from pathlib import Path


def haversine_km(lat1, lng1, lat2, lng2):
    """Расстояние по прямой между двумя точками, км."""
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    )
    return 6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def parse_point(lat, lng):
    """(lat, lng) из строк. ValueError, если это не координаты на Земле.

    ``float()`` принимает "nan" и "inf", поэтому одной конвертации мало.
    """
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        raise ValueError("invalid coordinates") from None
    if not (math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError("coordinates out of range")
    return lat, lng


def parse_pair(value):
    """Строка "lat,lng" → (lat, lng)."""
    parts = (value or "").split(",")
    if len(parts) != 2:
        raise ValueError("expected lat,lng")
    return parse_point(*parts)


NEAR_BORDER_KM = 20  # ближе иностранцам нужен пропуск, а у дороги возможны мины


@functools.cache
def _afghan_border():
    """Граница Таджикистана с Афганистаном: [(широта, долгота)], © участники OpenStreetMap, ODbL."""
    return json.loads((Path(__file__).parent / "afghan_border.json").read_text())


def km_to_afghanistan(lat, lng):
    """Расстояние до границы. Плоская проекция: на таких расстояниях ошибка — доли процента."""
    kx, ky = 111.32 * math.cos(math.radians(lat)), 110.95
    points = [((x - lng) * kx, (y - lat) * ky) for y, x in _afghan_border()]
    best = math.inf
    for (ax, ay), (bx, by) in itertools.pairwise(points):
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = min(max(-(ax * dx + ay * dy) / length, 0), 1) if length else 0
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best
