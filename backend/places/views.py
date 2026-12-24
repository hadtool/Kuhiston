from datetime import date
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Min, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, translate_url
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _

from booking.models import BookingObject
from kuhiston import brand
from kuhiston.geo import haversine_km
from kuhiston.languages import suggested_language
from kuhiston.moderation import check_place
from kuhiston.seasons import SEASONS, is_good_month, season_labels, season_of_month
from live.models import Responder
from routes.models import RouteStop
from routes.views import published_routes
from tours.models import Tour
from users.models import User

from .collections import all_collections
from .first_trip import first_trips
from .forms import MAX_PHOTOS, VolunteerPlaceForm
from .models import Country, Place, PlaceCategory, PlacePhoto, Region

PLACES_PER_PAGE = 24
NEARBY_LIMIT = 4
MAX_PENDING_PLACES = 10
SAME_PLACE_KM = 0.3
BEFORE_TRIP_CHECKED = date(2026, 12, 24)
MIDDLE_MONTH = {"winter": 1, "spring": 4, "summer": 7, "autumn": 10}
PLAN_FROM_REGION = 4  # столько мест обычно помещается в три дня


def _language(request):
    return getattr(request, "LANGUAGE_CODE", settings.LANGUAGE_CODE)


def map_bounds():
    """Прямоугольник, в который помещаются все открытые места: «запад,юг,восток,север»."""
    box = Place.objects.published().aggregate(
        west=Min("longitude"), south=Min("latitude"), east=Max("longitude"), north=Max("latitude"),
    )
    return ",".join(str(value) for value in box.values()) if box["west"] is not None else ""


def first_visit(request):
    """С чего начать тому, кто о стране почти ничего не знает: готовые поездки и порядок действий."""
    trips = first_trips()
    return render(request, "first.html", {
        "trips": trips, "photo_credits": [trip["cover"] for trip in trips if trip["cover"] and trip["cover"].source_url],
    })


def home(request):
    """Главная страница: карта MapTiler + фильтр по категориям.

    Места подгружаются на фронтенде по API (задача «ближайшие места»).
    Здесь только категории для фильтра и API-ключ карты.
    """
    if suggested := suggested_language(request):
        response = redirect(translate_url(request.path, suggested))
        patch_vary_headers(response, ["Accept-Language", "Cookie", "Referer"])
        return response
    lang = _language(request)
    categories = [
        {
            "code": c.code,
            "name": c.get_name(lang),
        }
        for c in PlaceCategory.objects.filter(places__in=Place.objects.published()).distinct()
    ]
    js_strings = {
        "fav": _("В избранное"),
        "been": _("Я здесь был"),
        "near_title": _("Ближайшие места"),
        "plan_these": _("Собрать из них поездку"),
        "routes_title": _("Готовые маршруты"),
        "own_plan": _("Собрать свою поездку"),
        "edit_plan": _("Открыть в планировщике"),
        "pick_start": _("Нажмите на карту, чтобы указать, откуда вы едете"),
        "open_app": _("В навигаторе"),
        "back": _("Назад"),
        "h": _("ч"),
        "offline_hint": _("Сохраните регион: описания, координаты и фото откроются без интернета. Карта запоминает участки, которые вы уже посмотрели."),
        "geo_fail": _("Не удалось определить местоположение"),
        "more": _("Подробнее"),
        "elevation": _("Высота"),
        "m": _("м"),
        "to_plan": _("Добавить в поездку"),
        "search_empty": _("Ничего не найдено"),
        "good_now": _("Сейчас сезон"),
        "gpx": _("Скачать GPX"),
        "offline_storage_full": _("Не хватило места на устройстве"),
        "loading": _("Загрузка…"),
        "no_places": _("Рядом пока нет мест"),
        "slow_map": _("Карта загружается дольше обычного."),
        "reload": _("Обновить"),
        "places_list": _("Открыть список мест"),
        "request_error": _("Не удалось получить данные"),
        "difficulty": _("Сложность доступа"),
        "hours": _("Часы работы"),
        "fee": _("Входная цена"),
        "seasons": _("Рекомендуемое время"),
        "region": _("Регион"),
        "route_empty": _("Рядом не найдено мест"),
        "km": _("км"),
        "days": _("дн."),
        "points_noun": _("точек"),
        "day_label": _("День"),
        "min": _("мин"),
        "nav_btn": _("Построить маршрут"),
        "book_btn": _("Забронировать рядом"),
        "nav_fallback": _("Маршрут по прямой (сервис недоступен)"),
        "nav_transport": _("Способ передвижения"),
        "nav_driving": _("На автомобиле"),
        "nav_foot": _("Пешком"),
        "nav_bike": _("На велосипеде"),
        "offline_btn": _("Офлайн-режим"),
        "offline_download": _("Скачать"),
        "offline_downloading": _("Скачивание…"),
        "offline_saved_ok": _("Сохранено офлайн"),
        "offline_remove": _("Удалить"),
        "offline_retry": _("Докачать"),
        "offline_missing": _("Не скачалось файлов: %s. Нажмите ещё раз, когда связь станет лучше."),
        "offline_saved_places": _("Сохранено в телефоне"),
        "offline_empty": _("Регионы не найдены"),
        "offline_places": _("мест(а)"),
        "promoted": _("Продвинутое"),
    }
    context = {
        "maptiler_api_key": settings.MAPTILER_API_KEY,
        "categories": categories,
        "js_strings": js_strings,
        "bounds": map_bounds(),
        "country_names": ", ".join(c.get_name(lang) for c in Country.objects.active()) or brand.APP_NAME,
        "current_season": season_of_month(timezone.localdate().month),
    }
    return render(request, "home.html", context)


def donate(request):
    """Страница добровольных донатов (Этап 7)."""
    return render(request, "donate.html", {"donate_url": settings.DONATE_URL})


def before_trip(request):
    """Виза, пропуска и правила. Меняя текст, обновите дату проверки."""
    if not Country.objects.active().filter(code="tj").exists():
        raise Http404
    return render(request, "before.html", {"checked": BEFORE_TRIP_CHECKED})


def privacy(request):
    return render(request, "privacy.html")


def more(request):
    """Все разделы сразу: на телефоне в нижнюю панель помещаются только главные."""
    return render(request, "more.html")


def sos(request):
    """Экстренная страница: номера, координаты, памятка. Работает без сети."""
    return render(request, "sos.html", {"countries": Country.objects.active(), "js_strings": {
        "locating": _("Определяю координаты…"),
        "fail": _("Не удалось получить координаты. Включите геолокацию и выйдите на открытое место."),
        "accuracy": _("Точность: ±%s м"),
        "altitude": _("Высота: %s м"),
        "copied": _("Координаты скопированы"),
        "message": _("Мне нужна помощь. Мои координаты: %s"),
    }})


def passport(request):
    """«Мой Таджикистан»: избранное и посещённые места (хранятся в браузере)."""
    regions = [{"code": r.code, "name": r.get_name(_language(request))} for r in Region.objects.filter(country__is_active=True) if r.code]
    return render(request, "passport.html", {
        "regions": regions,
        "js_strings": {
            "of": _("из"),
            "empty_fav": _("Отмечайте места сердечком — они появятся здесь, и из них можно собрать поездку."),
            "empty_visited": _("Побывали где-то? Нажмите «Я здесь был» на странице места и получите штамп."),
            "load_fail": _("Не удалось загрузить места. Проверьте интернет."),
            "m": _("м"),
            "badge_first": _("Первый штамп"),
            "badge_five": _("Пять мест"),
            "badge_history": _("Знаток истории: 5 исторических мест"),
            "badge_high": _("Выше 3000 метров"),
            "badge_roof": _("Крыша мира: выше 4000 метров"),
            "badge_regions": _("Во всех регионах страны"),
        },
    })


def place_list(request):
    """Каталог мест: поиск и фильтры. Работает без карты и без JavaScript."""
    language = _language(request)
    places = Place.objects.published().with_ratings().select_related("category", "region").prefetch_related("photos")
    query = request.GET.get("q", "").strip()[:100]
    category, region, season = (request.GET.get(key, "") for key in ("category", "region", "season"))
    countries = list(Country.objects.active())
    country = next((c for c in countries if c.code == request.GET.get("country")), None)
    if country:
        places = places.filter(region__country=country)
    if category:
        places = places.filter(category__code=category)
    if region:
        places = places.filter(region__code=region)
    if season in dict(SEASONS):
        # Фильтр в Python: поиск внутри JSON-списка не работает на SQLite.
        month = MIDDLE_MONTH[season]
        places = [p for p in places if is_good_month(p.recommended_seasons, month)]
    else:
        places = list(places)
    if query:
        # Тоже в Python: LOWER() в SQLite не понимает кириллицу.
        needle = query.casefold()
        places = [
            p for p in places
            if any(needle in text.casefold() for text in (
                p.name_ru, p.name_en, p.name_tg, p.description_ru, p.description_en, p.description_tg,
            ))
        ]
    page = Paginator(places, PLACES_PER_PAGE).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "places/list.html", {
        "page": page,
        "query": query,
        "categories": [
            {"code": c.code, "name": c.get_name(language)}
            for c in PlaceCategory.objects.filter(places__in=Place.objects.published()).distinct()
        ],
        "regions": [
            {"code": r.code, "name": r.get_name(language)}
            for r in Region.objects.filter(
                places__in=Place.objects.published(), **({"country": country} if country else {}),
            ).distinct() if r.code
        ],
        "all_regions": Region.objects.with_places(),
        "collections": [{"title": c.get_title(language), "url": c.get_absolute_url()} for c in all_collections()],
        "seasons": SEASONS,
        "countries": countries if len(countries) > 1 else [],
        "country_name": (country or countries[0]).get_name(language) if country or len(countries) == 1 else "",
        "current": {"country": country.code if country else "", "category": category, "region": region, "season": season},
        "filters_query": params.urlencode(),
    })


def region_detail(request, code):
    """Страница области: «что посмотреть в …» — так ищут поездку в поисковиках."""
    language = _language(request)
    region = get_object_or_404(Region.objects.with_places().select_related("country"), code=code)
    places = list(
        Place.objects.published().filter(region=region).with_ratings()
        .select_related("category", "region").prefetch_related("photos")
    )
    # Сначала места с фотографиями: первая строка решает, останется ли человек.
    places.sort(key=lambda place: not place.photos.all())
    lat, lng = (sum(axis) / len(places) for axis in zip(*(place.get_coordinates() for place in places)))
    city = min(
        region.country.cities.all(), default=None,
        key=lambda c: haversine_km(lat, lng, float(c.latitude), float(c.longitude)),
    )
    plan = {"must": ",".join(str(place.pk) for place in places[:PLAN_FROM_REGION])}
    if city:
        plan["start"] = city.code
    name = region.get_name(language)
    return render(request, "places/region.html", {
        "region": region,
        "name": name,
        "places": places,
        "highlights": ", ".join(place.get_name(language) for place in places[:3]),
        "top": max((place.elevation_m for place in places if place.elevation_m), default=None),
        "routes": published_routes().filter(pk__in=RouteStop.objects.filter(place__in=places).values("route")),
        "booking_objects": BookingObject.objects.visible().filter(region=region).select_related("category")[:6],
        "plan_query": urlencode(plan, safe=","),
        "others": Region.objects.with_places().filter(country=region.country).exclude(pk=region.pk),
        "json_ld": {
            "@context": "https://schema.org", "@type": "TouristDestination", "name": name,
            "url": request.build_absolute_uri(request.path),
            "containedInPlace": {"@type": "Country", "name": region.country.get_name(language)},
            "includesAttraction": [place.json_ld(language, request) for place in places],
        },
    })


def collection_detail(request, country, code):
    """Подборка: одна тема или один сезон в одной стране."""
    language = _language(request)
    collections = [c for c in all_collections() if c.country.code == country]
    current = next((c for c in collections if c.code == code), None)
    if current is None:
        raise Http404
    places = sorted(current.places, key=lambda place: not place.photos.all())
    heights = [place.elevation_m for place in places if place.elevation_m]
    plan = {"interests": code} if current.category else {"month": MIDDLE_MONTH[code]}
    return render(request, "places/collection.html", {
        "title": current.get_title(language),
        "country": current.country,
        "is_season": current.category is None,
        "places": places,
        "highlights": ", ".join(place.get_name(language) for place in places[:4]),
        "lowest": min(heights, default=None),
        "highest": max(heights, default=None),
        "needs_permit": any(place.region.needs_permit for place in places),
        "needs_offroad": [p for p in places if p.access_difficulty == Place.AccessDifficulty.NEED_OFFROAD],
        "plan_query": urlencode(plan),
        "others": [{"title": c.get_title(language), "url": c.get_absolute_url()} for c in collections if c is not current],
        "json_ld": {
            "@context": "https://schema.org", "@type": "ItemList", "name": current.get_title(language),
            "numberOfItems": len(places),
            "itemListElement": [
                {"@type": "ListItem", "position": n, "item": place.json_ld(language, request)}
                for n, place in enumerate(places, start=1)
            ],
        },
    })


def place_detail(request, pk):
    """Страница места: её можно открыть по ссылке, найти в поиске, распечатать."""
    language = _language(request)
    place = get_object_or_404(
        Place.objects.published().with_ratings().select_related("category", "region__country").prefetch_related("photos"), pk=pk,
    )
    others = Place.objects.published().exclude(pk=pk).with_ratings().select_related("category", "region").prefetch_related("photos")
    nearby = sorted(others, key=place.distance_to)[:NEARBY_LIMIT]
    for other in nearby:
        other.distance_km = round(place.distance_to(other))
    month = timezone.localdate().month
    json_ld = {"@context": "https://schema.org", **place.json_ld(language, request)}
    if place.reviews_count:
        json_ld["aggregateRating"] = {
            "@type": "AggregateRating", "ratingValue": round(place.average_rating, 1), "reviewCount": place.reviews_count,
        }
    return render(request, "places/detail.html", {
        "place": place,
        "photo_credits": [photo for photo in place.photos.all() if photo.source_url],
        "json_ld": json_ld,
        "name": place.get_name(language),
        "description": place.get_description(language),
        "seasons": season_labels(place.recommended_seasons),
        "good_now": bool(place.recommended_seasons) and is_good_month(place.recommended_seasons, month),
        "nearby": nearby,
        "currency": place.region.country.get_currency(language),
        "booking_objects": BookingObject.objects.visible().filter(places=place).select_related("category")[:4],
        "tours_count": Tour.objects.visible().filter(places=place).count(),
        "responders_count": Responder.objects.about(place).count(),
        "reviews": place.reviews.select_related("author")[:20],
        "needs_permit": place.region.needs_permit,
        "high_altitude": (place.elevation_m or 0) >= 3000,
        "js_strings": {
            "weather_fail": _("Прогноз сейчас недоступен"),
            "review_saved": _("Спасибо! Отзыв сохранён"),
            "review_fail": _("Не удалось сохранить отзыв"),
            "review_pick": _("Выберите оценку"),
            "mm": _("мм"),
        },
    })


def volunteers(request):
    """Кто такие волонтёры и как им стать. Стать можно в одно нажатие: места всё равно проверяет модератор."""
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect(f"{reverse('users:signup')}?as=volunteer")
        request.user.allow("volunteer")
        messages.success(request, _("Вы волонтёр. Добавьте первое место."))
        return redirect("places:volunteer_place_add")
    published = Q(added_places__moderation_status=Place.ModerationStatus.PUBLISHED)
    people = User.objects.filter(is_active=True, is_staff=False).annotate(places_count=Count("added_places", filter=published))
    return render(request, "places/volunteers.html", {
        "people": people.filter(places_count__gt=0).order_by("-places_count", "pk")[:20],
        "places_total": Place.objects.published().count(),
    })


@login_required
def volunteer_place_add(request, pk=None):
    """Место от волонтёра: новое или своё, пока его не опубликовали. Публикует модератор."""
    if not request.user.is_volunteer():
        return redirect("places:volunteers")
    own = request.user.added_places.exclude(moderation_status=Place.ModerationStatus.PUBLISHED)
    place = get_object_or_404(own, pk=pk) if pk else None
    others = own.filter(moderation_status=Place.ModerationStatus.PENDING).exclude(pk=pk)
    is_full = others.count() >= MAX_PENDING_PLACES
    form = VolunteerPlaceForm(
        request.POST or None, request.FILES or None, instance=place, language=request.LANGUAGE_CODE,
    )
    if request.method == "POST" and not is_full and form.is_valid():
        _save_submission(request, form)
        return redirect("places:volunteer_place_add")
    return render(request, "places/volunteer_place_form.html", {
        "form": form, "place": place, "is_full": is_full, "submissions": request.user.added_places.order_by("-created_at")[:20],
    })


def _save_submission(request, form):
    with transaction.atomic():
        place = form.save(commit=False)
        place.added_by = request.user
        # Та же проверка, что и в админке: запрещённые слова сразу отклоняем.
        rude = check_place(place)
        place.moderation_status = Place.ModerationStatus.REJECTED if rude else Place.ModerationStatus.PENDING
        place.save()
        taken = place.photos.count()
        for index, image in enumerate(form.cleaned_data["photos"][:max(MAX_PHOTOS - taken, 0)]):
            PlacePhoto.objects.create(place=place, image=image, sort_order=taken + index)
    if rude:
        messages.warning(request, _("Заявка сохранена, но требует ручной проверки модератором."))
    else:
        messages.success(request, _("Место отправлено на проверку."))
    others = Place.objects.published().exclude(pk=place.pk)
    same = next((other for other in others if place.distance_to(other) < SAME_PLACE_KM), None)
    if same:
        messages.info(request, _("Совсем рядом уже есть «%s». Если это то же место, модератор объединит их.") % same.get_name(request.LANGUAGE_CODE))
