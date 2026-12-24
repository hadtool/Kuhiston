from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, F, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from booking.views import url_maker
from kuhiston.limits import spend
from places.models import City
from users.models import User

from .forms import HostForm, ReportForm, ReviewForm, StayRequestForm
from .models import Host, StayRequest, StayReview
from .notify import notify_guest, notify_host

REQUESTS_PER_DAY = 5
REPORTS_PER_DAY = 10
MAX_OPEN = 5  # ещё не отвеченных просьб у одного гостя
KEEP = timedelta(days=30)  # потом контакт гостя стираем


def _good_reviews(host_ids):
    """Сколько гостей остались довольны каждым хозяином."""
    rows = StayReview.objects.visible().filter(request__host__in=host_ids, is_good=True).exclude(
        author=F("request__host__owner"),
    ).values("request__host").annotate(n=Count("pk"))
    return {row["request__host"]: row["n"] for row in rows}


def host_list(request):
    hosts = Host.objects.visible().select_related("city")
    if request.user.is_authenticated:
        hosts = hosts.exclude(blocked=request.user)
    city = request.GET.get("city", "")
    household = request.GET.get("household", "")
    cities = City.objects.filter(pk__in=hosts.values("city"))
    if city:
        hosts = hosts.filter(city__code=city)
    if household in Host.Household.values:
        hosts = hosts.filter(household=household)
    hosts = list(hosts[:120])
    good = _good_reviews([host.pk for host in hosts])
    for host in hosts:
        host.good = good.get(host.pk, 0)
    return render(request, "hosting/list.html", {
        "hosts": hosts, "cities": cities, "city": city, "household": household, "households": Host.Household.choices,
    })


@login_required
@never_cache
def host_detail(request, pk):
    host = get_object_or_404(Host.objects.visible().exclude(blocked=request.user).select_related("city", "owner"), pk=pk)
    is_own = host.owner_id == request.user.pk
    form = StayRequestForm(request.POST or None, host=host, initial={"contact": request.user.email})
    if request.method == "POST" and host.is_demo:
        messages.info(request, _("Это выдуманный пример. Заявку отправить некому."))
        return redirect(host)
    if request.method == "POST" and not is_own and form.is_valid():
        return _send_request(request, host, form)
    return render(request, "hosting/detail.html", {
        "host": host, "form": form, "is_own": is_own,
        "reviews": StayReview.objects.visible().filter(request__host=host).exclude(author=host.owner).select_related("request")[:20],
    })


def _send_request(request, host, form):
    request.user.remember_language()
    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)  # два нажатия подряд ждут друг друга
        waiting = request.user.stay_requests.filter(status=StayRequest.Status.NEW, arrive__gte=timezone.localdate())
        if waiting.filter(host=host).exists():
            messages.info(request, _("Вы уже написали этому хозяину. Подождите ответа."))
            return redirect("hosting:requests")
        if waiting.count() >= MAX_OPEN or not spend(request.user, "stay-request", REQUESTS_PER_DAY):
            messages.warning(request, _("Вы написали уже многим хозяевам. Дождитесь ответов."))
            return redirect("hosting:requests")
        request_obj = form.save(commit=False)
        request_obj.host, request_obj.guest = host, request.user
        request_obj.save()
    notify_host(request_obj, False, url_maker(request))
    messages.success(request, _("Письмо отправлено. Адрес и телефон откроются, если хозяин согласится."))
    return redirect("hosting:requests")


@never_cache
def host_edit(request):
    """Анкета хозяина. Гостю сайта показываем, как всё устроено."""
    if not request.user.is_authenticated:
        if request.method == "POST":
            return redirect_to_login(request.path, "users:login")
        return render(request, "hosting/host_form.html")
    host = Host.objects.filter(owner=request.user).first()
    form = HostForm(request.POST or None, instance=host, language=request.LANGUAGE_CODE)
    if request.method == "POST" and form.is_valid():
        form.save(request.user)
        request.user.remember_language()
        messages.success(request, _("Сохранено. Модератор свяжется с вами, прежде чем открыть анкету гостям."))
        return redirect("hosting:requests")
    return render(request, "hosting/host_form.html", {"form": form, "host": host})


@login_required
@require_POST
def host_toggle(request):
    host = get_object_or_404(Host, owner=request.user)
    host.is_open = not host.is_open
    host.save(update_fields=["is_open"])
    return redirect("hosting:requests")


@login_required
@never_cache
def requests_page(request):
    """Обе стороны на одной странице: кто просится ко мне и к кому прошусь я."""
    if cache.add("hosting:cleanup", 1, 3600):
        StayRequest.objects.filter(arrive__lt=timezone.localdate() - KEEP).update(contact="—")
    own = Prefetch("reviews", queryset=StayReview.objects.filter(author=request.user), to_attr="my_reviews")
    host = Host.objects.filter(owner=request.user).first()
    received = []
    if host:
        received = list(host.requests.select_related("guest").prefetch_related(own)[:100])
        about = StayReview.objects.visible().filter(request__guest__in=[r.guest_id for r in received]).exclude(
            author=F("request__guest"),
        )
        found = {}
        for review in about.select_related("request"):
            found.setdefault(review.request.guest_id, []).append(review)
        for request_obj in received:
            request_obj.about_guest = found.get(request_obj.guest_id, [])
    return render(request, "hosting/requests.html", {
        "host": host, "received": received,
        "sent": request.user.stay_requests.select_related("host__city").prefetch_related(own)[:100],
    })


@login_required
@require_POST
def request_answer(request, pk, answer):
    Status = StayRequest.Status
    request_obj = get_object_or_404(StayRequest.objects.select_related("host__owner", "guest"), pk=pk, host__owner=request.user)
    accepted = answer == "accept"
    if accepted and request_obj.is_closed:
        messages.warning(request, _("После жалобы принять этого гостя нельзя."))
    elif accepted and not request_obj.is_ahead:
        messages.warning(request, _("Эта дата уже прошла."))
    elif request_obj.change_status(Status.ACCEPTED if accepted else Status.DECLINED, allowed_from=[Status.NEW]):
        notify_guest(request_obj, accepted, url_maker(request))
        messages.success(request, _("Готово, гость получит ответ."))
    return redirect("hosting:requests")


@login_required
@require_POST
def request_cancel(request, pk):
    """Передумать может и гость, и хозяин, даже если уже договорились."""
    Status = StayRequest.Status
    mine = Q(guest=request.user) | Q(host__owner=request.user)
    request_obj = get_object_or_404(StayRequest.objects.filter(mine).select_related("host__owner", "guest"), pk=pk)
    if request_obj.can_cancel and request_obj.change_status(Status.CANCELLED, allowed_from=[Status.NEW, Status.ACCEPTED]):
        if request_obj.guest_id == request.user.pk:
            notify_host(request_obj, True, url_maker(request))
        else:
            notify_guest(request_obj, False, url_maker(request))
        messages.success(request, _("Встреча отменена."))
    return redirect("hosting:requests")


def _own_request(request, pk):
    """Просьба, где человек — одна из сторон."""
    mine = Q(guest=request.user) | Q(host__owner=request.user)
    return get_object_or_404(StayRequest.objects.filter(mine).select_related("host", "guest"), pk=pk)


@login_required
def review_add(request, pk):
    request_obj = _own_request(request, pk)
    if not request_obj.can_review or request_obj.reviews.filter(author=request.user).exists():
        return redirect("hosting:requests")
    form = ReviewForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        StayReview.objects.get_or_create(request=request_obj, author=request.user, defaults=form.cleaned_data)
        messages.success(request, _("Спасибо! Отзыв появится, когда напишет и другая сторона, или через две недели."))
        return redirect("hosting:requests")
    return render(request, "hosting/text_form.html", {
        "form": form, "title": _("Как всё прошло"), "button": _("Отправить отзыв"),
        "note": _("Другая сторона увидит ваш отзыв, только когда напишет свой, или через две недели."),
    })


def _part(request_obj):
    """После жалобы люди больше не видят контактов друг друга, а будущие встречи отменяются."""
    Status = StayRequest.Status
    between = StayRequest.objects.select_for_update(of=("self",)).filter(host=request_obj.host, guest=request_obj.guest)
    between = list(between.select_related("host__owner", "guest"))
    StayRequest.objects.filter(pk__in=[r.pk for r in between]).update(is_closed=True)
    # Начавшуюся встречу не отменяем: о ней ещё можно написать отзыв.
    ahead = [r for r in between if r.can_cancel and (r.status == Status.NEW or r.arrive > timezone.localdate())]
    return [r for r in ahead if r.change_status(Status.CANCELLED, allowed_from=[Status.NEW, Status.ACCEPTED])]


@login_required
def report(request, pk):
    """Жалоба по встрече. Если жалуется гость, которого приняли, анкету сразу убираем до разбора."""
    request_obj = _own_request(request, pk)
    by_guest = request_obj.guest_id == request.user.pk
    form = ReportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if not spend(request.user, "stay-report", REPORTS_PER_DAY):
            messages.warning(request, _("Сегодня вы отправили уже много жалоб. Если вам грозит опасность, звоните 112."))
            return redirect("hosting:requests")
        with transaction.atomic():
            complaint = form.save(commit=False)
            complaint.author, complaint.host = request.user, request_obj.host
            complaint.guest = None if by_guest else request_obj.guest
            complaint.save()
            if by_guest and request_obj.status == StayRequest.Status.ACCEPTED:
                Host.objects.filter(pk=request_obj.host_id).update(moderation_status=Host.ModerationStatus.PENDING)
            if not by_guest:
                request_obj.host.blocked.add(request_obj.guest)
            cancelled = _part(request_obj)
        for other in cancelled:
            if by_guest:
                notify_host(other, True, url_maker(request))
            else:
                notify_guest(other, False, url_maker(request))
        messages.success(request, _("Спасибо, что сказали. Модератор разберётся."))
        return redirect("hosting:requests")
    return render(request, "hosting/text_form.html", {
        "form": form, "title": _("Пожаловаться"), "button": _("Отправить жалобу"),
        "note": _("Жалобу увидит только модератор. Если вам грозит опасность, сначала звоните 112."),
    })
