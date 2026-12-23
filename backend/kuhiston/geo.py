"""Гео-помощники: расстояния и безопасный разбор координат из запроса."""

import math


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
