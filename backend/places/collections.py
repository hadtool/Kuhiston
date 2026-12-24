"""Подборки для поиска: «Таджикистан: горячие источники», «Таджикистан зимой».

Страница существует, только если мест достаточно: пустые подборки вредят и людям, и позициям в поиске.
"""

from dataclasses import dataclass

from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from kuhiston.seasons import SEASONS, normalize_seasons

from .models import Country, Place

MIN_PLACES = 3

SEASON_TITLES = {
    "spring": _("%(country)s весной: куда поехать"),
    "summer": _("%(country)s летом: куда поехать"),
    "autumn": _("%(country)s осенью: куда поехать"),
    "winter": _("%(country)s зимой: куда поехать"),
}


@dataclass
class Collection:
    country: Country
    code: str  # код категории или сезона
    places: list
    category: object = None

    def get_title(self, language):
        name = self.country.get_name(language)
        if self.category:
            return f"{name}: {self.category.get_name(language).lower()}"
        return SEASON_TITLES[self.code] % {"country": name}

    def get_absolute_url(self):
        return reverse("places:collection", args=[self.country.code, self.code])


def all_collections():
    """Все подборки открытых стран, один запрос к местам."""
    places = Place.objects.published().with_ratings().select_related("category", "region__country").prefetch_related("photos")
    by_theme, by_season, categories = {}, {}, {}
    for place in places:
        country = place.region.country
        categories[place.category.code] = place.category
        by_theme.setdefault((country, place.category.code), []).append(place)
        for season in normalize_seasons(place.recommended_seasons):
            by_season.setdefault((country, season), []).append(place)
    found = [
        Collection(country, code, items, categories[code])
        for (country, code), items in sorted(by_theme.items(), key=lambda row: (row[0][0].position, categories[row[0][1]].position))
    ]
    order = [code for code, _label in SEASONS]
    for (country, season), items in sorted(by_season.items(), key=lambda row: (row[0][0].position, order.index(row[0][1]))):
        # Сначала места, ради которых стоит приехать именно в этот сезон, а не круглый год.
        items.sort(key=lambda place: len(normalize_seasons(place.recommended_seasons)))
        found.append(Collection(country, season, items))
    return [collection for collection in found if len(collection.places) >= MIN_PLACES]
