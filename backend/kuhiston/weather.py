"""Прогноз погоды для места через Open-Meteo (без ключа, данные CC BY 4.0)."""

import json
import os
import urllib.parse
import urllib.request
from datetime import date

from django.core.cache import cache
from django.utils.dates import WEEKDAYS_ABBR
from django.utils.translation import gettext as _

WEATHER_URL = os.environ.get("WEATHER_API_URL", "https://api.open-meteo.com/v1/forecast")
TIMEOUT = 5
CACHE_SECONDS = 60 * 60


def describe(code):
    """Код погоды WMO → (эмодзи, подпись)."""
    if code == 0:
        return "☀️", _("ясно")
    if code in (1, 2):
        return "🌤️", _("переменная облачность")
    if code == 3:
        return "☁️", _("пасмурно")
    if code in (45, 48):
        return "🌫️", _("туман")
    if 51 <= code <= 67 or 80 <= code <= 82:
        return "🌧️", _("дождь")
    if 71 <= code <= 77 or code in (85, 86):
        return "🌨️", _("снег")
    if code >= 95:
        return "⛈️", _("гроза")
    return "🌡️", ""


def _fetch(lat, lng, elevation):
    params = {
        "latitude": round(lat, 2),
        "longitude": round(lng, 2),
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
        "wind_speed_unit": "ms",
        "timezone": "Asia/Dushanbe",
        "forecast_days": 5,
    }
    if elevation is not None:
        # В горах сетка модели усредняет рельеф — реальная высота уточняет температуру.
        params["elevation"] = elevation
    with urllib.request.urlopen(f"{WEATHER_URL}?{urllib.parse.urlencode(params)}", timeout=TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))["daily"]


def forecast(lat, lng, elevation=None):
    """Прогноз на 5 дней или None, если сервис недоступен."""
    key = f"weather:{lat:.2f}:{lng:.2f}:{elevation}"
    daily = cache.get(key)
    if daily is None:
        try:
            daily = _fetch(lat, lng, elevation)
        except Exception:
            return None
        cache.set(key, daily, CACHE_SECONDS)
    days = []
    for i, day in enumerate(daily["time"]):
        if daily["temperature_2m_max"][i] is None or daily["weather_code"][i] is None:
            continue
        icon, label = describe(daily["weather_code"][i])
        days.append({
            "date": day,
            # Браузеры не знают таджикских дней недели, поэтому подпись даёт сервер.
            "weekday": str(WEEKDAYS_ABBR[date.fromisoformat(day).weekday()]),
            "icon": icon,
            "label": label,
            "t_max": round(daily["temperature_2m_max"][i]),
            "t_min": round(daily["temperature_2m_min"][i]),
            "precipitation_mm": daily["precipitation_sum"][i],
            "wind_ms": daily["wind_speed_10m_max"][i],
        })
    return days
