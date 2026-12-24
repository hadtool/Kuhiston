"""«Первый раз в Таджикистане»: несколько готовых поездок, которые открываются в планировщике.

Места ищем по названию: номера в разных базах разные. Если какого-то места нет, поездку не показываем.
"""

from dataclasses import dataclass
from urllib.parse import urlencode

from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from .models import City, Place


@dataclass(frozen=True)
class FirstTrip:
    title: str
    text: str
    start: str
    days: int
    month: int
    names: tuple
    face: str  # место, чьё фото станет обложкой


TRIPS = [
    FirstTrip(
        _("Горные озёра за 4 дня"), _("Искандеркуль, Семь озёр и древний Пенджикент. Старт и финиш в Душанбе, лучше летом и в начале осени."),
        "dushanbe", 4, 8, ("Озеро Искандеркуль", "Древний Пенджикент", "Семь озёр (Маргузорские озёра)"),
        "Озеро Искандеркуль",
    ),
    FirstTrip(
        _("Памир за 12 дней"), _("Горячие источники, крепости Вахана и высокогорные озёра. Нужны пропуск в ГБАО и внедорожник. Один день оставлен, чтобы привыкнуть к высоте."),
        "dushanbe", 12, 8, (
            "Памирский ботанический сад", "Источник Гарм-Чашма", "Крепость Каахка", "Крепость Ямчун", "Озеро Яшилькуль", "Мургаб",
            "Озеро Каракуль",
        ), "Озеро Каракуль",
    ),
    FirstTrip(
        _("Два дня рядом с Самаркандом"), _("Если вы уже в Узбекистане: Пенджикент, Саразм и Семь озёр сразу за границей. Проверьте, что виза позволяет вернуться."),
        "panjakent", 2, 9, ("Древний Пенджикент", "Саразм", "Семь озёр (Маргузорские озёра)"),
        "Семь озёр (Маргузорские озёра)",
    ),
    FirstTrip(
        _("Первый день в Душанбе"), _("Музей, парк Рудаки, дворец Навруз и крепость Гиссар недалеко от города. Подойдёт в любое время года."),
        "dushanbe", 1, 0, ("Национальный музей Таджикистана", "Парк Рудаки", "Дворец Кохи Навруз", "Крепость Гиссар"),
        "Крепость Гиссар",
    ),
]


def first_trips():
    names = {name for trip in TRIPS for name in trip.names}
    places = {p.name_ru: p for p in Place.objects.published().filter(name_ru__in=names).prefetch_related("photos")}
    cities = set(City.objects.filter(country__is_active=True).values_list("code", flat=True))
    found = []
    for trip in TRIPS:
        stops = [places.get(name) for name in trip.names]
        if None in stops or trip.start not in cities:
            continue
        query = {"start": trip.start, "days": trip.days, "month": trip.month, "fixed": ",".join(str(place.pk) for place in stops)}
        cover = next(iter(places[trip.face].photos.all()), None)
        found.append({
            "title": trip.title, "text": trip.text, "days": trip.days, "stops": stops, "cover": cover,
            "url": f"{reverse('trips:plan')}?{urlencode(query, safe=',')}",
        })
    return found
