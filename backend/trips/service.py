"""Связывает планировщик с базой: отбор мест, матрица дорог, предупреждения."""

import re
from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.db.models import Count, Q
from django.urls import reverse
from django.utils.translation import gettext as _

from booking.models import BookingObject
from kuhiston.geo import haversine_km, parse_pair
from kuhiston.routing import travel_matrix
from kuhiston.seasons import is_good_month
from places.models import City, Country, Place
from roads.service import bad_segments, is_bad, roads_on_the_way

from .planner import DAY_MINUTES, Candidate, build_schedule, plan_order

MAX_DAYS = 21
MAX_CANDIDATES = 45  # публичный OSRM принимает до 100 точек в матрице
MAX_FIXED = 40
LONG_DRIVE_MINUTES = 6 * 60
HELPER_CATEGORIES = ["guide", "transport"]
MAX_HELPERS = 4
PLAN_KEYS = ["start", "days", "month", "pace", "return", "fixed"]

# Правило акклиматизации (Wilderness Medical Society / CDC Yellow Book): выше
# 3000 м поднимать высоту ночёвки не более чем на 500 м за сутки.
ALTITUDE_THRESHOLD = 3000
ALTITUDE_STEP = 500
FIRST_NIGHT_LIMIT = 2750

class PlanError(ValueError):
    """Неверные параметры запроса — текст можно показать пользователю."""


@dataclass
class PlanParams:
    start: tuple
    start_name: str
    start_elevation: int | None
    country: Country
    days: int = 3
    month: int = 0
    pace: str = "normal"
    interests: list = field(default_factory=list)
    difficulty: list = field(default_factory=list)
    return_to_start: bool = True
    must: list = field(default_factory=list)
    fixed: list = field(default_factory=list)
    skip: list = field(default_factory=list)


def _int(value, default, low, high):
    try:
        return min(max(int(value), low), high)
    except (TypeError, ValueError):
        return default


def _ids(value):
    ids = []
    for part in (value or "").split(","):
        if part.strip().isdigit() and len(part.strip()) < 10 and int(part) not in ids:
            ids.append(int(part))
    return ids[:MAX_FIXED]


def _codes(value):
    return [code for code in (value or "").split(",") if code]


def _country_at(point):
    """Страна точки — по ближайшему известному месту: отдельная база границ не нужна."""
    places = Place.objects.published().select_related("region__country")
    nearest = min(places, key=lambda place: haversine_km(*point, *place.get_coordinates()), default=None)
    return nearest.region.country if nearest else Country.objects.active().first()


def parse_params(query, language):
    """QueryDict → PlanParams. Одни и те же параметры у страницы, API и GPX."""
    start = query.get("start") or ""
    cities = City.objects.filter(country__is_active=True).select_related("country")
    city = cities.filter(code=start).first() if start else cities.first()
    if city:
        point, name = (float(city.latitude), float(city.longitude)), city.get_name(language)
        elevation, country = city.elevation_m, city.country
    else:
        try:
            point = parse_pair(start)
        except ValueError:
            raise PlanError(_("Не удалось понять точку старта.")) from None
        name, elevation, country = _("Моя точка"), None, _country_at(point)
    return PlanParams(
        start=point,
        start_name=name,
        start_elevation=elevation,
        country=country,
        days=_int(query.get("days"), 3, 1, MAX_DAYS),
        month=_int(query.get("month"), 0, 0, 12),
        pace=query.get("pace") if query.get("pace") in DAY_MINUTES else "normal",
        interests=_codes(query.get("interests")),
        difficulty=_codes(query.get("difficulty")),
        return_to_start=query.get("return", "1") != "0",
        must=_ids(query.get("must")),
        fixed=_ids(query.get("fixed")),
        skip=_ids(query.get("skip")),
    )


def _load_places(params):
    """Места-кандидаты. Избранные (must) проходят мимо фильтров — их выбрал сам турист."""
    # Поездка не выходит за границу: для соседней страны нужны виза и другая дорога.
    published = Place.objects.published().filter(region__country=params.country).with_ratings()
    published = published.select_related("category", "region")
    if params.fixed:
        by_id = published.in_bulk(params.fixed)
        return [by_id[pk] for pk in params.fixed if pk in by_id]

    chosen = list(published.filter(pk__in=params.must))
    others = published.exclude(pk__in=params.must + params.skip)
    if params.interests:
        others = others.filter(category__code__in=params.interests)
    if params.difficulty:
        others = others.filter(access_difficulty__in=params.difficulty)
    others = [p for p in others if not params.month or is_good_month(p.recommended_seasons, params.month)]
    others.sort(key=lambda p: haversine_km(*params.start, *p.get_coordinates()))
    return chosen + others[:max(MAX_CANDIDATES - len(chosen), 0)]


def _score(place):
    """Ценность места. Платное продвижение сюда намеренно не входит."""
    rating = place.rating_avg
    # Одна «пятёрка» не должна перевешивать: сглаживаем к нейтральной оценке 3.5.
    count = place.rating_count
    smoothed = ((rating or 0) * count + 3.5 * 3) / (count + 3)
    # Место, ради которого стоит остановиться на полдня, ценнее памятника на 30 минут.
    return 10 + place.visit_minutes / 12 + (smoothed - 3.5) * 4


def _roads(params, places, language):
    """(дороги на пути, предупреждения). «Нет отчётов» не значит «дорога открыта»."""
    points = [params.start, *(p.get_coordinates() for p in places)]
    if params.return_to_start:
        points.append(params.start)
    known = roads_on_the_way(points, params.country)
    if known is None:
        # Пути не знаем: в список «на пути» ничего не пишем, но о плохих участках страны предупреждаем.
        return [], [{"code": "road", "text": _(
            "Не удалось проверить ваш путь. В стране есть участок «%(road)s»: %(status)s (отчёт от %(date)s). Узнайте, не едете ли вы через него."
        ) % _road_facts(segment, report, language)} for segment, report in bad_segments(params.country)]
    warnings = [{"code": "road", "text": (
        _("По пути участок «%(road)s». Отчёт от %(date)s: %(status)s.") % _road_facts(segment, report, language) + " " + report.comment
    ).strip()} for segment, report in known if is_bad(report)]
    return [{
        "name": segment.get_name(language),
        "status": report.status if report else None,
        "label": str(report.get_status_display()) if report else _("Нет свежих отчётов"),
        "date": f"{report.travelled_on:%d.%m.%Y}" if report else None,
    } for segment, report in known], warnings


def _road_facts(segment, report, language):
    return {
        "road": segment.get_name(language), "date": f"{report.travelled_on:%d.%m.%Y}",
        "status": str(report.get_status_display()).lower(),
    }


def _warnings(params, places, days):
    warnings = []
    if any(p.region.needs_permit for p in places):
        warnings.append({"code": "permit", "text": _(
            "Маршрут проходит по ГБАО (Памир): иностранцам нужен пропуск. Его оформляют вместе с "
            "электронной визой или в ОВИР — проверьте актуальные правила до поездки."
        )})
    if any(p.near_border and not p.region.needs_permit for p in places):
        warnings.append({"code": "border_permit", "text": _(
            "В Хатлоне ближе 20 км к Афганистану иностранцам тоже нужен пропуск. Его выдаёт консульское управление МИД в Душанбе."
        )})
    if any(p.region.needs_permit or p.near_border for p in places):
        warnings.append({"code": "border", "text": _(
            "Часть пути идёт вдоль афганской границы. Не сходите с дороги: там есть мины, и отмечены они не везде. "
            "Держите при себе паспорт и пропуск."
        )})
    if params.month:
        off_season = [p for p in places if not is_good_month(p.recommended_seasons, params.month)]
        for place in off_season:
            warnings.append({"code": "season", "place_id": place.pk})
    if any(p.access_difficulty == Place.AccessDifficulty.NEED_OFFROAD for p in places):
        warnings.append({"code": "offroad", "text": _("К некоторым местам нужен внедорожник.")})
    if any(d["drive_min"] > LONG_DRIVE_MINUTES for d in days):
        warnings.append({"code": "long_drive", "text": _(
            "Есть дни, где больше 6 часов за рулём. Выезжайте с рассветом: горные дороги опасны в темноте."
        )})
    if any(d["altitude_warning"] for d in days):
        warnings.append({"code": "altitude", "text": _(
            "Высота ночёвки растёт слишком быстро. Выше 3000 м врачи советуют подниматься не более чем на "
            "500 м за ночь — добавьте день на акклиматизацию."
        )})
    return warnings


def _local_names(place, country):
    """Название для водителя: на местном языке и на русском."""
    names = [place.name_tg if country.code == "tj" else "", place.name_ru]
    return list(dict.fromkeys(filter(None, names)))


def _altitude_warning(previous, current):
    if current is None:
        return False
    if previous is None or previous < FIRST_NIGHT_LIMIT:
        return current >= ALTITUDE_THRESHOLD
    return current >= ALTITUDE_THRESHOLD and current - previous > ALTITUDE_STEP


def _helpers(places, language):
    """Гиды и водители, работающие на этом маршруте. Кто охватывает больше мест, тот выше: продвижение не влияет."""
    found = (
        BookingObject.objects.visible().filter(category__code__in=HELPER_CATEGORIES, places__in=places)
        .annotate(covers=Count("places", filter=Q(places__in=places), distinct=True))
        .select_related("category", "region__country").order_by("-covers", "pk")[:MAX_HELPERS]
    )
    return [{
        "name": obj.get_name(language),
        "category": obj.category.get_name(language),
        "url": obj.get_absolute_url(),
        "covers": obj.covers,
        "price": " ".join([
            _("от"), f"{obj.price_from.normalize():f}", obj.region.country.get_currency(language), str(obj.get_price_unit_display()),
        ]) if obj.price_from else "",
    } for obj in found]


def share_query(query):
    """Параметры плана для ссылки в заявке: только известные и только простые символы."""
    clean = {key: query[key] for key in PLAN_KEYS if re.fullmatch(r"[\w.,-]{1,300}", query.get(key, ""), re.ASCII)}
    if "," in clean.get("start", ""):
        del clean["start"]  # точные координаты человека в чужие руки и в базу не отдаём
    return urlencode(clean, safe=",") if clean.get("fixed") else ""


def make_plan(params, language):
    """Готовый план поездки словарём для JSON."""
    places = _load_places(params)
    if not places:
        return {"days": [], "warnings": [], "skipped": [], "totals": None, "order": [], "source": None}

    points = [params.start] + [p.get_coordinates() for p in places]
    km, minutes, source = travel_matrix(points)
    day_minutes = DAY_MINUTES[params.pace]

    if params.fixed:
        order, skipped = list(range(1, len(places) + 1)), []
    else:
        candidates = [Candidate(p.pk, p.visit_minutes, _score(p), p.category.code) for p in places]
        order, skipped = plan_order(
            candidates, minutes, km, params.days, day_minutes, params.return_to_start, params.must,
        )
    schedule = build_schedule(
        order, [0] + [p.visit_minutes for p in places], minutes, km, day_minutes, params.return_to_start,
    )

    with_booking = set(
        BookingObject.objects.visible().filter(places__in=places).values_list("places", flat=True)
    )
    elevation_of = [params.start_elevation] + [p.elevation_m for p in places]
    days, night_elevation = [], params.start_elevation
    position, driven = 0, 0.0  # откуда едем и сколько минут этого отрезка позади
    last_known = params.start_elevation  # высота последней точки, где она известна
    for number, day in enumerate(schedule, start=1):
        events = []
        for event in day.events:
            target = places[event.node - 1] if event.node else None
            item = {
                "kind": event.kind,
                "minutes": round(event.minutes),
                "arrives": event.arrives,
                "name": target.get_name(language) if target else params.start_name,
            }
            driven += event.minutes if event.kind == "drive" else 0
            if event.arrives:
                position, driven = event.node, 0.0
                if elevation_of[position] is not None:
                    last_known = elevation_of[position]
            if event.kind == "drive":
                item["km"] = round(event.km, 1)
            else:
                item.update({
                    "place_id": target.pk,
                    "local_names": _local_names(target, params.country),
                    "url": target.get_absolute_url(),
                    "category": target.category.get_name(language),
                    "category_code": target.category.code,
                    "difficulty": target.get_access_difficulty_display(),
                    "lat": float(target.latitude),
                    "lng": float(target.longitude),
                    "elevation_m": target.elevation_m,
                    "in_season": not params.month or is_good_month(target.recommended_seasons, params.month),
                })
            events.append(item)
        is_last = number == len(schedule)
        night = None
        altitude_warning = False
        if not is_last and day.events:
            # Ночуем там, где закончился день: у места, до которого доехали
            # (даже если осмотр утром), или где-то по дороге.
            final = day.events[-1]
            place = places[final.node - 1] if final.node and final.arrives else None
            night = {
                "name": place.get_name(language) if place else None,
                "elevation_m": place.elevation_m if place else None,
                "booking_url": f"{reverse('booking:object_list')}?place={place.pk}"
                if place and place.pk in with_booking else None,
            }
            sleeping_at = night["elevation_m"]
            if not final.arrives:
                # Ночёвка в дороге: точной высоты нет, берём долю пути между двумя известными.
                ahead = elevation_of[final.node]
                sleeping_at = last_known
                if last_known is not None and ahead is not None:
                    sleeping_at += (ahead - last_known) * driven / minutes[position][final.node]
            altitude_warning = _altitude_warning(night_elevation, sleeping_at)
            if sleeping_at is not None:
                night_elevation = sleeping_at
        days.append({
            "day": number,
            "events": events,
            "drive_min": round(day.drive_minutes),
            "drive_km": round(day.drive_km, 1),
            "visit_min": round(day.visit_minutes),
            "night": night,
            "altitude_warning": altitude_warning,
        })

    chosen = [places[node - 1] for node in order]
    roads, road_warnings = _roads(params, chosen, language)
    elevations = [p.elevation_m for p in chosen if p.elevation_m is not None]
    fees = [p.entrance_fee for p in chosen if p.entrance_fee]
    return {
        "start": {"lat": params.start[0], "lng": params.start[1], "name": params.start_name},
        "country": params.country.get_name(language),
        "return_to_start": params.return_to_start,
        "days": days,
        "days_requested": params.days,
        "order": [p.pk for p in chosen],
        "skipped": [{"id": p.pk, "name": p.get_name(language)} for p in places if p.pk in skipped],
        "warnings": road_warnings + _warnings(params, chosen, days),
        "roads": roads,
        "source": source,
        "helpers": _helpers(chosen, language),
        "totals": {
            "places": len(chosen),
            "km": round(sum(d["drive_km"] for d in days)),
            "drive_min": sum(d["drive_min"] for d in days),
            "max_elevation_m": max(elevations, default=None),
            "fees": float(sum(fees)),
            "currency": params.country.get_currency(language),
        },
    }


def available_interests(language):
    """Категории, в которых есть опубликованные места."""
    from places.models import PlaceCategory

    categories = PlaceCategory.objects.filter(places__in=Place.objects.published()).annotate(n=Count("places"))
    return [{"code": c.code, "name": c.get_name(language), "count": c.n} for c in categories]
