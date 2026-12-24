from django import template
from django.conf import settings
from django.utils.translation import get_language

from places.models import City

register = template.Library()


@register.inclusion_tag("_point_picker.html")
def point_picker():
    """Выбор точки на карте вместо ручного ввода координат (js/picker.js)."""
    language = get_language()
    return {
        "maptiler_api_key": settings.MAPTILER_API_KEY,
        "cities": [
            {"name": city.get_name(language), "lat": f"{city.latitude:.6f}", "lng": f"{city.longitude:.6f}"}
            for city in City.objects.filter(country__is_active=True).select_related("country")
        ],
    }
