from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from booking.views import url_maker
from chat.forms import ComplaintForm
from chat.models import Conversation
from chat.service import Refused, is_muted
from kuhiston.limits import spend

from . import service
from .forms import DirectionForm, DriverForm, PostForm
from .models import Driver, HitchMatch, HitchPost, is_on_way
from .notify import notify_match

POSTS_SHOWN = 60
POSTS_PER_DAY = 6
MAX_ACTIVE = 3
PROPOSALS_PER_DAY = 15
Kind = HitchPost.Kind
Status = HitchMatch.Status


def _driver(user):
    return Driver.objects.filter(user=user).first() if user.is_authenticated else None


def _show(posts, language):
    for post in posts:
        post.title = post.direction(language)
    return posts


def _in_direction(posts, form):
    """Те, кому по пути. Если указан один конец, ищем совпадение только по нему."""
    start, finish = (form.cleaned_data[name] for name in ("start", "finish")) if form.is_valid() else (None, None)
    if start and finish and start != finish:
        # Водитель берёт попутчиков внутри своего пути, пассажир ищет машину, которая проедет его путь целиком.
        return [
            p for p in posts
            if is_on_way((start, finish), (p.start, p.finish)) or is_on_way((p.start, p.finish), (start, finish))
        ]
    return [p for p in posts if start in (None, p.start) and finish in (None, p.finish)]


def post_list(request):
    if cache.add("hitch:cleanup", 1, 3600):
        service.clean_up()
    language = request.LANGUAGE_CODE
    form = DirectionForm(request.GET or None, language=language)
    driver = _driver(request.user)
    context = {"form": form, "driver": driver, "totals": HitchPost.objects.active().aggregate(
        need=Count("pk", filter=Q(kind=Kind.NEED)), offer=Count("pk", filter=Q(kind=Kind.OFFER)),
    )}
    if request.user.is_authenticated:
        visible = HitchPost.objects.for_reader(request.user).with_stops()
        offers = [post for post in visible.filter(kind=Kind.OFFER, author__driver__isnull=False)[:POSTS_SHOWN] if post.free_seats]
        context["offers"] = _show(_in_direction(offers, form), language)
        if driver:
            needs = visible.filter(kind=Kind.NEED)
            if not (driver.is_woman and driver.is_checked):
                needs = needs.filter(women_only=False)
            context["needs"] = _show(_in_direction(needs[:POSTS_SHOWN], form), language)
        context["asked"] = set(HitchMatch.objects.filter(
            Q(driver=request.user) | Q(passenger=request.user),
        ).values_list("post_id", flat=True))
        context["waiting"] = HitchMatch.objects.filter(post__author=request.user, status=Status.NEW).count()
    return render(request, "hitch/list.html", context)


@login_required
def post_add(request, kind):
    if kind not in Kind.values:
        raise Http404
    if kind == Kind.OFFER and not _driver(request.user):
        messages.info(request, _("Сначала расскажите о машине."))
        return redirect("hitch:driver")
    form = PostForm(request.POST or None, language=request.LANGUAGE_CODE, kind=kind)
    if request.method == "POST" and form.is_valid():
        if is_muted(request.user):
            messages.warning(request, _("На вас поступило несколько жалоб. Модератор их разберёт, и вы снова сможете писать новым людям."))
        elif HitchPost.objects.active().filter(author=request.user).count() >= MAX_ACTIVE:
            messages.warning(request, _("Можно держать три объявления сразу. Уберите лишнее."))
        elif not spend(request.user, "hitch-post", POSTS_PER_DAY):
            messages.warning(request, _("На сегодня объявлений достаточно. Продолжите завтра."))
        else:
            form.instance.author = request.user
            form.save()
            request.user.remember_language()
            messages.success(request, _("Опубликовано. Предложения придут сюда."))
        return redirect("hitch:mine")
    return render(request, "hitch/form.html", {"form": form, "kind": kind, "stops": [
        {"key": key, "point": [float(stop.latitude), float(stop.longitude)], "name": stop.get_name(request.LANGUAGE_CODE)}
        for key, stop in form.fields["start"].found.items()
    ], "js_strings": {
        "searching": _("Ищем вас…"), "no_location": _("Телефон не дал местоположение. Выберите место сами."), "km": _("км"),
    }})


@login_required
def driver_edit(request):
    form = DriverForm(request.POST or None, instance=_driver(request.user))
    if request.method == "POST" and form.is_valid():
        form.instance.user = request.user
        form.save()
        messages.success(request, _("Машина сохранена. Теперь вам видны просьбы пассажиров."))
        return redirect("hitch:list")
    return render(request, "hitch/driver.html", {"form": form})


@login_required
@require_POST
def propose(request, pk):
    post = get_object_or_404(HitchPost.objects.for_reader(request.user).select_related("author"), pk=pk)
    driver = _driver(request.user)
    if post.kind == Kind.NEED and (not driver or post.women_only and not (driver.is_woman and driver.is_checked)):
        raise Http404
    people = request.POST.get("people", "1")
    people = int(people) if people.isdecimal() and 1 <= int(people[:3]) <= post.people else 1
    if not spend(request.user, "hitch-propose", PROPOSALS_PER_DAY):
        messages.warning(request, _("Сегодня вы уже написали многим. Продолжите завтра."))
        return redirect("hitch:list")
    try:
        match = service.propose(request.user, post, people)
    except Refused as refusal:
        messages.warning(request, str(refusal))
        return redirect("hitch:list")
    request.user.remember_language()
    notify_match(match, post.author, False, url_maker(request))
    messages.success(request, _("Предложение отправлено. Когда человек согласится, откроется разговор."))
    return redirect("hitch:mine")


@login_required
@never_cache
def mine(request):
    user, language = request.user, request.LANGUAGE_CODE
    stops = [f"post__{name}" for name in ("start_city", "start_place", "finish_city", "finish_place")]
    matches = list(HitchMatch.objects.filter(Q(driver=user) | Q(passenger=user)).select_related(
        "post", "driver__driver", "passenger", *stops,
    )[:40])
    pairs = {
        (talk.low_id, talk.high_id): talk.pk
        for talk in Conversation.objects.of(user) if talk.is_open
    }
    for match in matches:
        match.title = match.post.direction(language)
        match.i_drive = match.driver_id == user.pk
        match.i_decide = match.post.author_id == user.pk
        match.other_name = match.other(user).public_name
        match.talk = pairs.get(tuple(sorted([match.driver_id, match.passenger_id])))
    return render(request, "hitch/mine.html", {
        "matches": matches, "posts": _show(list(HitchPost.objects.active().filter(author=user).with_stops()), language),
        "driver": _driver(user), "complaint": ComplaintForm(),
    })


@login_required
@require_POST
def post_close(request, pk):
    post = get_object_or_404(HitchPost, pk=pk, author=request.user)
    if post.matches.filter(status__in=HitchMatch.TOGETHER).exists():
        HitchPost.objects.filter(pk=pk).update(is_closed=True)
        post.matches.filter(status=Status.NEW).update(status=Status.DECLINED)
    else:
        post.delete()
    messages.success(request, _("Объявление убрано."))
    return redirect("hitch:mine")


@login_required
@require_POST
def step(request, pk, action):
    """Шаги поездки: согласие, отказ, отмена, «я в машине», «доехал»."""
    user = request.user
    steps = {
        "accept": (lambda: service.accept(user, pk), _("Договорились. Напишите, где и когда встретитесь.")),
        "decline": (lambda: service.decline(user, pk), _("Вы отказались.")),
        "cancel": (lambda: service.cancel(user, pk), _("Поездка отменена.")),
        "board": (lambda: service.board(user, pk, bool(request.POST.get("share"))), _("Хорошей дороги! Когда доедете, нажмите «Я доехал(а)».")),
        "arrive": (lambda: service.arrive(user, pk), _("Отлично, что вы доехали!")),
    }
    if action not in steps:
        raise Http404
    run, done = steps[action]
    try:
        match = run()
    except Refused as refusal:
        messages.warning(request, str(refusal))
        return redirect("hitch:mine")
    if not match:
        messages.warning(request, _("Состояние поездки уже изменилось. Проверьте ещё раз."))
        return redirect("hitch:mine")
    messages.success(request, done)
    if action == "accept":
        notify_match(match, match.other(user), True, url_maker(request))
        talk = Conversation.objects.get(**Conversation.pair(match.driver, match.passenger))
        return redirect("chat:detail", talk.pk)
    return redirect("hitch:mine")


@login_required
@require_POST
def report(request, pk):
    form = ComplaintForm(request.POST)
    if not form.is_valid() or not service.complain(request.user, pk, form.cleaned_data["reason"]):
        raise Http404
    messages.success(request, _("Спасибо. Модератор разберётся, а человек больше не сможет вам писать."))
    return redirect("hitch:mine")
