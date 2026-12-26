from copy import copy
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

from booking.calendar import reminder
from chat.service import is_muted
from kuhiston.limits import spend
from kuhiston.security import site_url
from places.models import City, Country, Place
from users.models import User

from . import feed
from .forms import CheckinForm, ResponderForm, SafeReturnForm
from .models import LINK_LIFE, Checkin, FamilyLink, Responder, SafeReturn, keep_link

CHECKINS_PER_DAY = 20
ANSWERS_PER_DAY = 10
RETURNS_PER_DAY = 20
RESPONDERS_SHOWN = 60
LANDMARKS = ["dushanbe", "khujand", "khorog"]  # подписи на карте, чтобы понять, где что


def _forget_old():
    if cache.add("live:cleanup", 1, 3600):
        Checkin.objects.outdated().delete()
        FamilyLink.objects.filter(expires_at__lt=timezone.now()).delete()
        Responder.objects.filter(until__lt=timezone.now()).delete()
        SafeReturn.forget_old()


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
            "safe_return": SafeReturn.objects.filter(user=request.user, back_at=None).first(),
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
            waiting = SafeReturn.objects.filter(user=request.user, back_at=None).first()
            if waiting:
                keep_link(request.user, waiting.due_at + SafeReturn.KEEP_AFTER)
            messages.success(request, _("Ссылка готова. Отправьте её тем, кому доверяете."))
        else:
            messages.success(request, _("Ссылка больше не работает."))
    return redirect("live:map")


def _family_url(request, user):
    link = FamilyLink.objects.filter(user=user, expires_at__gt=timezone.now()).first()
    return site_url(request, reverse("live:family", args=[link.token])) if link else ""


@login_required
@never_cache
def safe_return(request):
    """Контрольное время: куда иду и когда отмечусь."""
    _forget_old()
    current = SafeReturn.objects.filter(user=request.user).first()
    is_open = current is not None and current.back_at is None
    # Вернулся — следующая вылазка начинается с чистого листа.
    # Форме — своя копия: проверка меняет её поля, а на странице должно остаться то, что видят близкие.
    form = SafeReturnForm(request.POST or None, instance=copy(current) if is_open else None)
    if request.method == "POST" and form.is_valid():
        if not spend(request.user, "safe-return", RETURNS_PER_DAY):
            messages.warning(request, _("На сегодня изменений достаточно. Продолжите завтра."))
            return redirect("live:return")
        data = form.cleaned_data
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            SafeReturn.objects.update_or_create(user=request.user, defaults={
                **data, "back_at": None, "created_at": current.created_at if is_open else timezone.now(),
            })
            keep_link(request.user, data["due_at"] + SafeReturn.KEEP_AFTER)
        messages.success(request, _("Записали. Теперь отправьте ссылку тому, кто забеспокоится, если вы не вернётесь."))
        return redirect("live:return")
    return render(request, "live/return.html", {
        "form": form, "current": current, "is_open": is_open, "link_url": _family_url(request, request.user),
        "js_strings": {"copied": _("Ссылка скопирована")},
    })


@login_required
@require_POST
def safe_return_done(request):
    # Кнопка могла остаться во вкладке от прошлой вылазки: чужую отметку она ставить не должна.
    current = SafeReturn.objects.filter(user=request.user, back_at=None).first()
    if not current:
        return redirect("live:return")
    same = SafeReturn.objects.filter(user=request.user, back_at=None, created_at=current.created_at)
    if request.POST.get("trip") == current.uid and same.update(back_at=timezone.now()):
        messages.success(request, _("С возвращением! Близкие увидят, что всё хорошо."))
    else:
        messages.warning(request, _("Страница устарела, отметку не поставили. Проверьте маршрут ниже и нажмите ещё раз."))
    return redirect("live:return")


@login_required
@require_GET
def safe_return_remind(request):
    """Самому человеку: за полчаса до срока."""
    current = get_object_or_404(SafeReturn, user=request.user, back_at=None)
    return reminder(
        f"return-{current.uid}", current.due_at, alarm="-PT30M", title=_("Отметьтесь на сайте: вас ждут близкие"),
        description=site_url(request, reverse("live:return")),
    )


def _open_link(token):
    return get_object_or_404(
        FamilyLink.objects.select_related("user").filter(expires_at__gt=timezone.now(), user__is_active=True), token=token,
    )


@require_GET
@never_cache
def family_remind(request, token):
    """Близким: через полчаса после срока. Телефон напомнит сам, даже если наш сервер не работает."""
    link = _open_link(token)
    current = get_object_or_404(SafeReturn, user=link.user, back_at=None)
    return reminder(
        f"family-{current.uid}", current.due_at, alarm="PT30M",
        title=_("Проверьте: %s уже на связи?") % link.user.public_name, description=site_url(request, reverse("live:family", args=[token])),
    )


@never_cache
def family(request, token):
    link = _open_link(token)
    # Внутри функции: автостоп сам опирается на ссылку для близких.
    from hitch.models import SHARE_LIFE, HitchMatch
    ride = link.user.hitch_rides.filter(
        is_shared=True, boarded_at__gt=timezone.now() - SHARE_LIFE, status__in=[HitchMatch.Status.BOARDED, HitchMatch.Status.ARRIVED],
    ).order_by("-boarded_at").select_related("post").first()
    if ride:
        ride.title = ride.post.direction(request.LANGUAGE_CODE)
    response = render(request, "live/family.html", {
        "ride": ride, "back": SafeReturn.objects.filter(user=link.user).first(), "token": token,
        "person": link.user, "checkins": link.user.checkins.fresh().select_related("place"),
        "countries": Country.objects.active(), "expires_at": link.expires_at,
    })
    response["Referrer-Policy"] = "no-referrer"  # тайная ссылка не должна утечь на другие сайты
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
