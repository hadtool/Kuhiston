from datetime import timedelta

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

from chat.service import is_muted
from kuhiston.limits import spend
from kuhiston.security import site_url
from places.models import City, Country, Place
from users.models import User

from . import feed
from .forms import CheckinForm, ResponderForm
from .models import LINK_LIFE, Checkin, FamilyLink, Responder

CHECKINS_PER_DAY = 20
ANSWERS_PER_DAY = 10
RESPONDERS_SHOWN = 60
LANDMARKS = ["dushanbe", "khujand", "khorog"]  # подписи на карте, чтобы понять, где что


def _forget_old():
    if cache.add("live:cleanup", 1, 3600):
        Checkin.objects.outdated().delete()
        FamilyLink.objects.filter(expires_at__lt=timezone.now()).delete()
        Responder.objects.filter(until__lt=timezone.now()).delete()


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
        "copied": _("Ссылка скопирована"), "ask": _("Спросить того, кто там"),
    }, "cities": [
        {"name": city.get_name(request.LANGUAGE_CODE), "point": [float(city.latitude), float(city.longitude)]}
        for city in City.objects.filter(country__is_active=True, code__in=LANDMARKS)
    ], "places": [
        {"id": place.pk, "name": place.get_name(request.LANGUAGE_CODE), "point": place.get_coordinates()}
        for place in Place.objects.published()
    ], "responders_total": Responder.objects.active().count()}
    if request.user.is_authenticated:
        responders = _responders(request)
        # На карте один значок на место, какой бы человек там ни отвечал.
        context["askable"] = list({person.place_id: {
            "name": person.where_name, "point": person.place.get_coordinates(), "now": person.is_there_now,
            "url": reverse("chat:ask", args=["place", person.pk]),
        } for person in reversed(responders) if not person.is_vague}.values())
        link = FamilyLink.objects.filter(user=request.user, expires_at__gt=timezone.now()).first()
        context |= {
            "form": CheckinForm(language=request.LANGUAGE_CODE, initial={"place": request.GET.get("place")}),
            "responders": responders,
            "my_answer": Responder.objects.active().filter(user=request.user).select_related("place__region").first(),
            "mine": request.user.checkins.fresh().select_related("place"),
            "link": link,
            "link_url": site_url(request, reverse("live:family", args=[link.token])) if link else "",
        }
    return render(request, "live/map.html", context)


def _responders(request):
    """Кто согласился ответить. Имени и точки здесь нет, только место."""
    found = list(Responder.objects.for_reader(request.user)[:RESPONDERS_SHOWN])
    for person in found:
        person.where_name = person.where(request.LANGUAGE_CODE)
    # Со страницы места: сначала те, кто знает именно его. Памир и граница остаются на своих местах в списке.
    wanted = request.GET.get("about", "")
    return sorted(found, key=lambda person: person.is_vague or str(person.place_id) != wanted)


@login_required
def answer(request):
    """«Спросите меня»: включить или поправить."""
    current = Responder.objects.filter(user=request.user).first()
    form = ResponderForm(
        request.POST or None, instance=current, language=request.LANGUAGE_CODE,
        initial=None if current else {"place": request.GET.get("place")},
    )
    if request.method == "POST" and form.is_valid():
        if is_muted(request.user):
            messages.warning(request, _("На вас поступило несколько жалоб. Модератор их разберёт, и вы снова сможете писать новым людям."))
        elif not spend(request.user, "answer", ANSWERS_PER_DAY):
            messages.warning(request, _("На сегодня изменений достаточно. Продолжите завтра."))
        else:
            form.instance.user = request.user
            form.instance.created_at = timezone.now()
            form.instance.until = form.instance.created_at + timedelta(hours=form.cleaned_data["hours"])
            form.save()
            request.user.remember_language()
            messages.success(request, _("Готово. Вопросы придут в «Сообщения»."))
        return redirect("live:map")
    return render(request, "live/answer.html", {"form": form, "current": current})


@login_required
@require_POST
def answer_stop(request):
    Responder.objects.filter(user=request.user).delete()
    messages.success(request, _("Новых вопросов не будет. Начатые разговоры остались в «Сообщениях»."))
    return redirect("live:map")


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
    # Внутри функции: автостоп сам опирается на ссылку для близких.
    from hitch.models import SHARE_LIFE, HitchMatch
    ride = link.user.hitch_rides.filter(
        is_shared=True, boarded_at__gt=timezone.now() - SHARE_LIFE, status__in=[HitchMatch.Status.BOARDED, HitchMatch.Status.ARRIVED],
    ).order_by("-boarded_at").select_related("post").first()
    if ride:
        ride.title = ride.post.direction(request.LANGUAGE_CODE)
    response = render(request, "live/family.html", {
        "ride": ride,
        "person": link.user, "checkins": link.user.checkins.fresh().select_related("place"),
        "countries": Country.objects.active(), "expires_at": link.expires_at,
    })
    response["Referrer-Policy"] = "no-referrer"  # тайная ссылка не должна утечь на другие сайты
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
