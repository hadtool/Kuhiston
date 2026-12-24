from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from kuhiston.limits import spend
from places.models import City, Country, Place
from users.models import User

from . import feed
from .forms import CheckinForm
from .models import LINK_LIFE, Checkin, FamilyLink

CHECKINS_PER_DAY = 20
LANDMARKS = ["dushanbe", "khujand", "khorog"]  # подписи на карте, чтобы понять, где что


def _forget_old():
    if cache.add("live:cleanup", 1, 3600):
        Checkin.objects.outdated().delete()
        FamilyLink.objects.filter(expires_at__lt=timezone.now()).delete()


@require_GET
def api_live(request):
    """Одна и та же сводка для всех: её может раздавать CDN, не беспокоя сервер."""
    data, seconds = feed.current()
    response = JsonResponse(data)
    response["Cache-Control"] = f"public, max-age={seconds}, s-maxage={seconds}"
    return response


def live_map(request):
    _forget_old()
    context = {"js_strings": {
        "updated": _("Обновлено в"), "yesterday": _("вчера"), "km": _("км"),
        "empty": _("Пока отметок мало. Место появится здесь, когда в нём отметятся пять человек."),
        "fail": _("Не удалось загрузить карту. Проверьте связь."),
        "searching": _("Ищем вас…"), "no_location": _("Телефон не дал местоположение. Выберите место сами."),
        "far": _("Рядом нет мест из каталога. Можно добавить точку для близких."),
        "point_on": _("Точка добавлена. Её увидят только те, у кого есть ваша ссылка."), "point_off": _("Точка убрана."),
        "copied": _("Ссылка скопирована"),
    }, "cities": [
        {"name": city.get_name(request.LANGUAGE_CODE), "point": [float(city.latitude), float(city.longitude)]}
        for city in City.objects.filter(country__is_active=True, code__in=LANDMARKS)
    ], "places": [
        {"id": place.pk, "name": place.get_name(request.LANGUAGE_CODE), "point": place.get_coordinates()}
        for place in Place.objects.published()
    ]}
    if request.user.is_authenticated:
        link = FamilyLink.objects.filter(user=request.user, expires_at__gt=timezone.now()).first()
        context |= {
            "form": CheckinForm(language=request.LANGUAGE_CODE, initial={"place": request.GET.get("place")}),
            "mine": request.user.checkins.fresh().select_related("place"),
            "link": link,
            "link_url": request.build_absolute_uri(reverse("live:family", args=[link.token])) if link else "",
        }
    return render(request, "live/map.html", context)


@login_required
@require_POST
def checkin(request):
    form = CheckinForm(request.POST, language=request.LANGUAGE_CODE)
    if not form.is_valid():
        messages.warning(request, " ".join(error for errors in form.errors.values() for error in errors))
        return redirect("live:map")
    if not spend(request.user, "checkin", CHECKINS_PER_DAY):
        messages.warning(request, _("На сегодня отметок достаточно. Продолжите завтра."))
        return redirect("live:map")
    place, point = form.cleaned_data["place"], form.cleaned_data["point"]
    Checkin.objects.create(
        user=request.user, place=place, is_public=bool(place) and form.cleaned_data["is_public"],
        latitude=round(point[0], 6) if point else None, longitude=round(point[1], 6) if point else None,
    )
    messages.success(request, _("Отметка сохранена."))
    return redirect("live:map")


@login_required
@require_POST
def forget(request):
    """Удаляет отметки человека. С общей карты он пропадёт при ближайшем пересчёте."""
    request.user.checkins.all().delete()
    messages.success(request, _("Все ваши отметки удалены."))
    return redirect("live:map")


@login_required
@require_POST
def link_change(request):
    """Новая ссылка отключает старую; «выключить» убирает её совсем."""
    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)
        FamilyLink.objects.filter(user=request.user).delete()
        if request.POST.get("action") == "create":
            FamilyLink.objects.create(user=request.user, expires_at=timezone.now() + LINK_LIFE)
            messages.success(request, _("Ссылка готова. Отправьте её тем, кому доверяете."))
        else:
            messages.success(request, _("Ссылка больше не работает."))
    return redirect("live:map")


@never_cache
def family(request, token):
    link = get_object_or_404(
        FamilyLink.objects.select_related("user").filter(expires_at__gt=timezone.now(), user__is_active=True), token=token,
    )
    response = render(request, "live/family.html", {
        "person": link.user, "checkins": link.user.checkins.fresh().select_related("place"),
        "countries": Country.objects.active(), "expires_at": link.expires_at,
    })
    response["Referrer-Policy"] = "no-referrer"  # тайная ссылка не должна утечь на другие сайты
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
