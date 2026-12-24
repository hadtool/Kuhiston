from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from booking.views import url_maker
from places.models import Place
from users.models import User

from .forms import AgencyForm, DepartureForm, TourForm, TourRequestForm
from .models import Agency, ModerationStatus, Tour, TourDeparture, TourRequest
from .notify import notify_agency, notify_traveller

LENGTHS = {"1": (1, 1), "2-4": (2, 4), "5-9": (5, 9), "10": (10, 60)}
MAX_PENDING_TOURS = 20
REQUESTS_PER_DAY = 10
REPEAT_WINDOW = timedelta(minutes=10)


def tour_list(request):
    tours = Tour.objects.visible().for_cards()
    length = request.GET.get("days", "")
    if length in LENGTHS:
        tours = tours.filter(days__range=LENGTHS[length])
    place_id = request.GET.get("place", "")
    place = Place.objects.published().filter(pk=place_id).first() if place_id.isdecimal() else None
    if place:
        tours = tours.filter(places=place)
    return render(request, "tours/list.html", {
        "tours": tours[:120], "length": length, "place": place,
        "lengths": [("1", _("Один день")), ("2-4", _("2–4 дня")), ("5-9", _("5–9 дней")), ("10", _("10 дней и больше"))],
        "agencies": Agency.objects.visible().annotate(
            tours_count=Count("tours", filter=Q(tours__is_active=True, tours__moderation_status=ModerationStatus.PUBLISHED)),
        ),
    })


def agency_detail(request, pk):
    agency = get_object_or_404(Agency.objects.visible().select_related("city__country"), pk=pk)
    return render(request, "tours/agency.html", {
        "agency": agency, "tours": Tour.objects.visible().for_cards().filter(agency=agency),
    })


def tour_detail(request, pk):
    tour = get_object_or_404(Tour.objects.visible().for_cards(), pk=pk)
    if request.method == "POST" and not request.user.is_authenticated:
        return redirect_to_login(request.path, "users:login")
    form = TourRequestForm(request.POST or None, tour=tour)
    if request.method == "POST" and tour.agency.is_demo:
        messages.info(request, _("Это выдуманный пример. Заявку отправить некому."))
        return redirect(tour)
    if request.method == "POST" and form.is_valid():
        return _send_request(request, tour, form)
    return render(request, "tours/detail.html", {
        "tour": tour, "form": form, "name": tour.get_name(request.LANGUAGE_CODE),
    })


def _send_request(request, tour, form):
    request.user.remember_language()
    now = timezone.now()
    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)  # два нажатия подряд ждут друг друга
        get_object_or_404(Tour.objects.visible().select_for_update(of=("self",)), pk=tour.pk)
        sent = request.user.tour_requests.filter(created_at__gte=now - timedelta(days=1))
        if sent.count() >= REQUESTS_PER_DAY:
            messages.warning(request, _("Сегодня вы отправили слишком много заявок. Попробуйте завтра."))
            return redirect(tour)
        if sent.filter(tour=tour, status=TourRequest.Status.NEW, created_at__gte=now - REPEAT_WINDOW, **form.cleaned_data).exists():
            messages.info(request, _("Эта заявка уже отправлена."))
            return redirect("booking:my_requests")
        request_obj = form.save(commit=False)
        request_obj.tour, request_obj.tourist = tour, request.user
        request_obj.start_date, request_obj.departure = form.cleaned_data.get("start_date"), form.cleaned_data.get("departure")
        request_obj.save()
    notify_agency(request_obj, False, url_maker(request))
    messages.success(request, _("Заявка отправлена! Агентство свяжется с вами."))
    return redirect("booking:my_requests")


@login_required
@require_POST
def request_cancel(request, pk):
    with transaction.atomic():
        request_obj = get_object_or_404(
            TourRequest.objects.select_for_update(of=("self",)).select_related("tour__agency"), pk=pk, tourist=request.user,
        )
        cancelled = request_obj.can_cancel and request_obj.change_status(
            TourRequest.Status.CANCELLED, allowed_from=[request_obj.status],
        )
    if cancelled:
        notify_agency(request_obj, True, url_maker(request))
        messages.success(request, _("Заявка отменена."))
    return redirect("booking:my_requests")


# ---------- кабинет агентства ----------

def agency_edit(request):
    """Анкета агентства. Гостю показываем условия, как и на странице объявлений."""
    if not request.user.is_authenticated:
        if request.method == "POST":
            return redirect_to_login(request.path, "users:login")
        return render(request, "tours/agency_form.html")
    agency = Agency.objects.filter(owner=request.user).first()
    form = AgencyForm(request.POST or None, instance=agency, language=request.LANGUAGE_CODE)
    if request.method == "POST" and form.is_valid():
        form.save(request.user)
        request.user.allow("business")
        request.user.remember_language()
        messages.success(request, _("Сохранено. Туристы увидят агентство после проверки модератором."))
        return redirect("tours:cabinet")
    return render(request, "tours/agency_form.html", {"form": form, "agency": agency})


def _own_agency(request):
    return get_object_or_404(Agency.objects.select_related("city__country"), owner=request.user)


@login_required
def cabinet(request):
    agency = Agency.objects.filter(owner=request.user).first()
    if not agency:
        return redirect("tours:agency_edit")
    return render(request, "tours/cabinet.html", {
        "agency": agency, "tours": agency.tours.for_cards(),
        "requests": TourRequest.objects.filter(tour__agency=agency).select_related("tour")[:200],
    })


@login_required
def tour_edit(request, pk=None):
    agency = _own_agency(request)
    tour = get_object_or_404(agency.tours, pk=pk) if pk else None
    if not tour and agency.tours.filter(moderation_status=ModerationStatus.PENDING).count() >= MAX_PENDING_TOURS:
        messages.warning(request, _("У вас уже много туров на проверке. Дождитесь ответа."))
        return redirect("tours:cabinet")
    form = TourForm(request.POST or None, request.FILES or None, instance=tour, agency=agency, language=request.LANGUAGE_CODE)
    if request.method == "POST" and form.is_valid():
        tour = form.save()
        messages.success(request, _("Тур сохранён. Добавьте даты выезда, если они известны."))
        return redirect("tours:dates", tour.pk)
    return render(request, "tours/tour_form.html", {"form": form, "tour": tour})


@login_required
def dates(request, pk):
    """Даты выезда тура."""
    tour = get_object_or_404(_own_agency(request).tours, pk=pk)
    form = DepartureForm(request.POST or None, tour=tour)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                departure = form.save()
                # Кто уже просился на этот день, едет этим выездом.
                tour.requests.filter(departure=None, start_date=departure.start_date).update(departure=departure)
        except IntegrityError:  # ту же дату в эту же секунду добавили в другой вкладке
            messages.info(request, _("Такая дата уже есть."))
        return redirect("tours:dates", tour.pk)
    return render(request, "tours/dates.html", {
        "tour": tour, "form": form,
        "departures": tour.departures.filter(start_date__gte=timezone.localdate()).with_free_seats(),
    })


@login_required
@require_POST
def date_delete(request, pk):
    with transaction.atomic():  # подтверждение заявки ждёт эту же блокировку
        departure = get_object_or_404(TourDeparture.objects.select_for_update().filter(tour__agency=_own_agency(request)), pk=pk)
        if departure.taken:
            messages.warning(request, _("На эту дату уже едут люди. Сначала договоритесь с ними."))
        else:
            departure.delete()
    return redirect("tours:dates", departure.tour_id)


@login_required
@require_POST
def tour_toggle(request, pk):
    tour = get_object_or_404(_own_agency(request).tours, pk=pk)
    tour.is_active = not tour.is_active
    tour.save(update_fields=["is_active", "updated_at"])
    return redirect("tours:cabinet")


@login_required
@require_POST
def request_answer(request, pk, answer):
    Status = TourRequest.Status
    agency = _own_agency(request)
    with transaction.atomic():
        request_obj = get_object_or_404(TourRequest.objects.select_related("tour__agency", "tourist"), pk=pk, tour__agency=agency)
        if answer == "confirm" and request_obj.departure_id:
            # Блокируем выезд: два подтверждения сразу не должны продать одно место дважды.
            locked = TourDeparture.objects.select_for_update().filter(pk=request_obj.departure_id).first()
            free = TourDeparture.objects.with_free_seats().get(pk=locked.pk).free if locked else None
            if locked and request_obj.people > free:
                messages.warning(request, _("Свободных мест осталось %s. Заявка не подтверждена.") % free)
                return redirect("tours:cabinet")
        status = Status.CONFIRMED if answer == "confirm" else Status.REJECTED
        changed = request_obj.change_status(status, allowed_from=[Status.NEW])
    if changed:
        notify_traveller(request_obj, answer == "confirm", url_maker(request))
        messages.success(request, _("Заявка: %s.") % request_obj.get_status_display().lower())
    return redirect("tours:cabinet")
