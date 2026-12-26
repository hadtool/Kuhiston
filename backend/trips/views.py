from django.conf import settings
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dates import MONTHS
from django.utils.translation import gettext as _
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from kuhiston.limits import often
from places.models import Country, Place
from routes.models import Route

from .gpx import build_gpx, gpx_response, road_track
from .service import MAX_DAYS, PlanError, available_interests, make_plan, parse_params

GPX_PER_MINUTE = 10


def _language(request):
    return getattr(request, "LANGUAGE_CODE", settings.LANGUAGE_CODE)


class PlanView(APIView):
    """Подбор поездки по дням. Параметры — см. trips.service.parse_params."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "routing"

    def get(self, request):
        try:
            params = parse_params(request.query_params, _language(request))
        except PlanError as error:
            return Response({"error": str(error)}, status=400)
        return Response(make_plan(params, _language(request)))


def plan_page(request):
    """Страница планировщика. Все параметры живут в URL — ссылкой можно поделиться."""
    strings = {
        "day": _("День"),
        "h": _("ч"),
        "min": _("мин"),
        "km": _("км"),
        "m": _("м"),
        "loading": _("Считаю дороги и подбираю места…"),
        "error": _("Не удалось составить план. Проверьте интернет и попробуйте ещё раз."),
        "busy": _("Слишком много запросов подряд. Подождите минуту."),
        "empty": _("Под эти условия ничего не нашлось. Уберите часть фильтров или добавьте дни."),
        "drive_to": _("Дорога: %s"),
        "drive_partial": _("В пути, ночёвка по дороге. Направление: %s"),
        "night_at": _("Ночёвка рядом: %s"),
        "night_road": _("Ночёвка в пути"),
        "stay": _("Жильё, гиды и транспорт рядом"),
        "places": _("Мест"),
        "distance": _("Дорога"),
        "driving": _("За рулём"),
        "max_elevation": _("Высшая точка"),
        "fees": _("Билеты"),
        "season": _("Не лучший сезон для этого места"),
        "season_list": _("Не лучший сезон: %s"),
        "altitude": _("Быстрый набор высоты"),
        "skipped": _("Не поместилось в поездку: %s. Добавьте дни или выберите темп быстрее."),
        "over_days": _("Получается дней: %s — больше, чем вы хотели."),
        "short_days": _("Подходящих мест хватило на дней: %s. Чтобы заполнить остальные, выберите другой месяц или уберите фильтры."),
        "fallback": _("Сервис дорог недоступен, время посчитано приблизительно по прямой."),
        "saved_plan": _("Нет связи с сервером: показываем ваш последний сохранённый план."),
        "remove": _("Убрать из маршрута"),
        "up": _("Раньше"),
        "down": _("Позже"),
        "copied": _("Ссылка на план скопирована"),
        "geo_fail": _("Не удалось определить местоположение"),
        "my_point": _("Моё местоположение"),
        "start": _("Старт"),
        "finish": _("Возвращение"),
        "saved_opened": _("Это сохранённый план. Чтобы обновить дороги и погоду сезона, нажмите «Составить план»."),
        "open_saved": _("Открыть последний план"),
        "save_trip": _("Сохранить в телефон"),
        "saving": _("Скачиваем места, фото и памятки…"),
        "trip_saved": _("Сохранено: места, фото, памятки и SOS откроются без сети. Карта запомнит только просмотренное."),
        "missing": _("Не скачалось файлов: %s. Нажмите ещё раз, когда связь станет лучше."),
        "storage_full": _("Не хватило места на устройстве"),
        "trip_ready": _("Сохранено в телефоне"),
        "trip_retry": _("Докачать файлов: %s"),
        "companions": _("Найти попутчиков"),
        "together": _("Решить с друзьями"),
        "driver": _("Показать водителю"),
        "driver_copied": _("Скопировано: можно отправить водителю"),
        "copy": _("Скопировать"),
        "close": _("Закрыть"),
        "roads": _("Дороги на пути"),
        "roads_hint": _("Проехали здесь? Расскажите тем, кто едет следом."),
        "helpers": _("Кто может провести или отвезти"),
        "helpers_hint": _("План поездки приложим к заявке. Без комиссии."),
        "send_plan": _("Отправить план"),
        "covers": _("Мест на маршруте: %s"),
        "fav_none": _("В избранном пока пусто: отметьте места сердечком."),
    }
    return render(request, "trips/plan.html", {
        "countries": [
            {"name": country.get_name(_language(request)), "cities": [
                {"code": city.code, "name": city.get_name(_language(request))} for city in country.cities.all()
            ]}
            for country in Country.objects.active().prefetch_related("cities")
        ],
        "interests": available_interests(_language(request)),
        "difficulties": Place.AccessDifficulty.choices[:3],
        "months": [(number, str(name)) for number, name in MONTHS.items()],
        "current_month": timezone.localdate().month,
        "max_days": MAX_DAYS,
        "js_strings": strings,
        "maptiler_api_key": settings.MAPTILER_API_KEY,
    })


def _too_often(request):
    """Файл GPX считает дороги заново, а это десятки запросов к чужому серверу."""
    if often(request, "gpx", GPX_PER_MINUTE):
        return HttpResponse(_("Слишком много запросов подряд. Подождите минуту."), status=429, content_type="text/plain; charset=utf-8")
    return None


def plan_gpx(request):
    """Тот же план файлом GPX."""
    if refusal := _too_often(request):
        return refusal
    try:
        plan = make_plan(parse_params(request.GET, _language(request)), _language(request))
    except PlanError as error:
        return HttpResponseBadRequest(str(error))
    if not plan["order"]:
        return HttpResponseBadRequest(_("Под эти условия ничего не нашлось. Уберите часть фильтров или добавьте дни."))
    start = {"lat": plan["start"]["lat"], "lng": plan["start"]["lng"], "name": plan["start"]["name"]}
    points = [start]
    for day in plan["days"]:
        for event in day["events"]:
            if event["kind"] == "visit":
                points.append({
                    "lat": event["lat"], "lng": event["lng"], "ele": event["elevation_m"],
                    "name": event["name"], "desc": f"{_('День')} {day['day']} · {event['category']}",
                })
    if plan["return_to_start"]:
        points.append(start)
    return gpx_response(build_gpx(_("Поездка: %s") % plan["country"], points, road_track(points)), "trip")


def route_gpx(request, pk):
    """Готовый многодневный маршрут файлом GPX."""
    if refusal := _too_often(request):
        return refusal
    route = get_object_or_404(Route.objects.published(), pk=pk)
    language = _language(request)
    points = [
        {
            "lat": float(stop.place.latitude), "lng": float(stop.place.longitude),
            "ele": stop.place.elevation_m, "name": stop.place.get_name(language),
            "desc": f"{_('День')} {stop.day}" + (f" · {stop.note}" if stop.note else ""),
        }
        for stop in route.stops.open().select_related("place")
    ]
    return gpx_response(build_gpx(route.get_name(language), points, road_track(points)), f"route-{route.pk}")
