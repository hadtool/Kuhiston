from datetime import timedelta

import segno
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.db import transaction
from django.db.models import F, Q
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.safestring import mark_safe
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from kuhiston.limits import spend
from kuhiston.security import site_url
from places.models import Place, Region
from trips.service import share_query
from users.models import User

from .calendar import booking_calendar
from .forms import BookingObjectForm, BookingRequestForm, GuestReviewForm
from .models import BookingCategory, BookingObject, BookingRequest, GuestReview
from .notify import notify_owner, notify_tourist

MAX_WAITING = 10
REQUESTS_PER_DAY = 15
MAX_WITH_ALTERNATIVES = 5  # подбор стоит запроса, а старые отказы уже не важны
REPEAT_WINDOW = timedelta(minutes=10)  # та же заявка за это время — повтор из-за плохой связи


def url_maker(request):
    """Ссылки для писем: на языке получателя, а не того, кто нажал кнопку."""
    def make_url(name, language):
        with translation.override(language):
            return site_url(request, reverse(name))
    return make_url


def object_list(request):
    """Список активных объектов бронирования (с фильтром по месту и категории)."""
    qs = BookingObject.objects.visible().with_ratings().select_related("category", "region__country").order_by("-is_promoted", "name_ru")
    place_id = request.GET.get("place", "")
    category = request.GET.get("category", "")
    place = None
    if place_id:
        place = Place.objects.published().filter(pk=place_id).first() if place_id.isdecimal() else None
        qs = qs.filter(places=place) if place else qs.none()
    # В списках — только то, где что-то найдётся: пустых фильтров не показываем.
    regions = Region.objects.filter(booking_objects__in=BookingObject.objects.visible()).distinct()
    region = next((r for r in regions if r.code and r.code == request.GET.get("region")), None)
    if region:
        qs = qs.filter(region=region)
    categories = BookingCategory.objects.filter(booking_objects__in=qs).distinct()
    if category:
        qs = qs.filter(category__code=category)
    return render(request, "booking/objects.html", {
        "objects": qs, "place": place, "categories": categories, "current_category": category,
        "regions": [r for r in regions if r.code], "region": region,
    })


def object_detail(request, pk):
    """Карточка объекта бронирования + форма заявки (только для вошедших)."""
    obj = get_object_or_404(BookingObject.objects.visible().with_ratings().select_related("category", "region__country"), pk=pk)
    if request.method == "POST" and not request.user.is_authenticated:
        # PROJECT.md раздел 3: бронирование требует регистрации.
        return redirect_to_login(request.get_full_path(), "users:login")
    plan = share_query(QueryDict(request.GET.get("plan", "")))
    plan_text = ""
    if plan:
        plan_text = _("Хочу поехать по этому плану: %s") % f"{site_url(request, reverse('trips:plan'))}?{plan}"
    form = BookingRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        # План добавляем сами: в поле комментария его легко случайно стереть.
        form.cleaned_data["notes"] = form.instance.notes = "\n".join(filter(None, [form.cleaned_data["notes"], plan_text]))
        request.user.remember_language()
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)  # два нажатия подряд ждут друг друга
            # Объявление могли скрыть или удалить вместе с аккаунтом, пока гость заполнял форму.
            get_object_or_404(BookingObject.objects.visible().select_for_update(of=("self",)), pk=obj.pk)
            repeated = BookingRequest.objects.filter(
                booking_object=obj, tourist=request.user, status=BookingRequest.Status.NEW,
                created_at__gte=timezone.now() - REPEAT_WINDOW, **form.cleaned_data,
            ).exists()
            if not repeated and not spend(request.user, "booking-request", REQUESTS_PER_DAY):
                messages.warning(request, _("Сегодня вы отправили слишком много заявок. Попробуйте завтра."))
                return redirect("booking:my_requests")
            if not repeated:
                request_obj = form.save(commit=False)
                request_obj.booking_object = obj
                request_obj.tourist = request.user
                request_obj.save()
        if repeated:
            messages.info(request, _("Эта заявка уже отправлена. Владелец её видит."))
            return redirect("booking:my_requests")
        notify_owner(request_obj, "new", url_maker(request))
        messages.success(request, _("Заявка отправлена! Владелец свяжется с вами."))
        return redirect("booking:my_requests")
    return render(request, "booking/object_detail.html", {
        "object": obj,
        "object_name": obj.get_name(get_language()),
        "places": obj.places.published(),
        "form": form,
        "whatsapp_text": "\n".join(filter(None, [obj.get_name(get_language()), plan_text])),
        "plan_url": f"{reverse('trips:plan')}?{plan}" if plan else "",
        "reviews": GuestReview.objects.visible().filter(request__booking_object=obj).select_related("request")[:20],
    })


@login_required
def my_requests(request):
    """Заявки, которые отправил сам турист."""
    requests = request.user.booking_requests.select_related("booking_object__category", "booking_object__region", "review")
    requests = list(requests)
    found = {}
    for request_obj in [r for r in requests if r.needs_alternatives][:MAX_WITH_ALTERNATIVES]:
        obj = request_obj.booking_object
        if obj.pk not in found:
            found[obj.pk] = obj.alternatives()
        request_obj.alternatives = found[obj.pk]
    return render(request, "booking/my_requests.html", {
        "requests": requests, "tour_requests": request.user.tour_requests.select_related("tour__agency"),
    })


@login_required
@require_POST
def cancel_request(request, pk):
    """Отмена своей заявки туристом."""
    with transaction.atomic():  # та же блокировка, что у отзыва: иначе они могли бы пройти одновременно
        req_obj = get_object_or_404(BookingRequest.objects.select_for_update(), pk=pk, tourist=request.user)
        cancelled = req_obj.can_cancel and req_obj.change_status(BookingRequest.Status.CANCELLED, allowed_from=[req_obj.status])
    if cancelled:
        notify_owner(req_obj, "cancelled", url_maker(request))
        messages.success(request, _("Заявка отменена."))
    return redirect("booking:my_requests")


@login_required
@require_POST
def remind_owner(request, pk):
    """Турист один раз напоминает владельцу, который молчит больше суток."""
    req_obj = get_object_or_404(BookingRequest, pk=pk, tourist=request.user)
    waiting = BookingRequest.objects.filter(pk=pk, status=BookingRequest.Status.NEW, reminded_at=None)
    if req_obj.can_remind and waiting.update(reminded_at=timezone.now()):
        if notify_owner(req_obj, "reminder", url_maker(request)):
            messages.success(request, _("Напомнили владельцу. Если он не ответит, посмотрите другие предложения рядом."))
        else:
            BookingRequest.objects.filter(pk=pk).update(reminded_at=None)  # письма не было — попытка не потрачена
            messages.info(request, _("Письмо отправить не удалось. Позвоните владельцу или посмотрите другие предложения рядом."))
    return redirect("booking:my_requests")


@login_required
def review_add(request, pk):
    """Отзыв гостя о состоявшейся поездке."""
    req_obj = get_object_or_404(BookingRequest.objects.select_related("booking_object"), pk=pk, tourist=request.user)
    if not req_obj.can_review:
        return redirect("booking:my_requests")
    form = GuestReviewForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            fresh = BookingRequest.objects.select_for_update().get(pk=pk)
            if not fresh.can_review:
                return redirect("booking:my_requests")
            GuestReview.objects.get_or_create(request=fresh, defaults=form.cleaned_data)
        messages.success(request, _("Спасибо! Отзыв сохранён"))
        return redirect("booking:my_requests")
    return render(request, "booking/review_form.html", {"form": form, "object": req_obj.booking_object})


def object_add(request):
    """Владелец сам добавляет жильё, услуги гида или машину. Гостю показываем условия."""
    form = None
    if request.user.is_authenticated:
        waiting = request.user.owned_booking_objects.filter(
            moderation_status=BookingObject.ModerationStatus.PENDING,
        ).count()
        if waiting >= MAX_WAITING:
            messages.warning(request, _("У вас уже много объявлений на проверке. Дождитесь ответа."))
            return redirect("booking:my_panel")
        form = BookingObjectForm(request.POST or None, request.FILES or None, language=get_language())
        if request.method == "POST" and form.is_valid():
            form.save(request.user)
            request.user.remember_language()
            request.user.allow("business")
            messages.success(request, _("Объявление отправлено на проверку. Как только его одобрят, его увидят туристы."))
            return redirect("booking:my_panel")
    elif request.method == "POST":
        return redirect_to_login(request.path, "users:login")
    return render(request, "booking/object_form.html", {"form": form})


@login_required
def object_edit(request, pk):
    obj = get_object_or_404(BookingObject, pk=pk, owner=request.user)
    form = BookingObjectForm(request.POST or None, request.FILES or None, instance=obj, language=get_language())
    if request.method == "POST" and form.is_valid():
        form.save(request.user)
        messages.success(request, _("Изменения сохранены."))
        return redirect("booking:my_panel")
    return render(request, "booking/object_form.html", {"form": form, "object": obj})


@login_required
@require_POST
def object_toggle(request, pk):
    """Снять объявление на время (сезон кончился, всё занято) или вернуть."""
    obj = get_object_or_404(BookingObject, pk=pk, owner=request.user)
    obj.is_active = not obj.is_active
    obj.save(update_fields=["is_active", "updated_at"])
    return redirect("booking:my_panel")


@never_cache
def short_link(request, pk):
    """Адрес из QR-кода: короткий и без языка, поэтому гость попадает на страницу на своём языке."""
    obj = get_object_or_404(BookingObject.objects.select_related("region__country"), pk=pk)
    with translation.override(translation.get_language_from_request(request)):
        if not obj.is_visible:
            return redirect("booking:object_list")  # плакат висит, а объявление на зиму скрыли
        if request.method == "GET":
            BookingObject.objects.filter(pk=pk).update(qr_visits=F("qr_visits") + 1)
        return redirect(obj)


@login_required
def poster(request, pk):
    """Плакат с QR-кодом, который владелец печатает и вешает у себя."""
    obj = get_object_or_404(BookingObject.objects.visible().select_related("region__country"), pk=pk, owner=request.user)
    short_url = site_url(request, reverse('short_link', args=[pk]))
    # error="m": код читается, даже если плакат потёрся.
    qr = segno.make(short_url, error="m", micro=False).svg_inline(scale=8, border=2, omitsize=True)
    return render(request, "booking/poster.html", {"object": obj, "short_url": short_url, "qr": mark_safe(qr)})


@login_required
def my_panel(request):
    """Личный кабинет владельца места: объекты и заявки на них."""
    objects = BookingObject.objects.filter(owner=request.user).select_related("category", "region__country")
    requests = BookingRequest.objects.filter(booking_object__owner=request.user).select_related("booking_object")
    requests = list(requests)
    confirmed = [r for r in requests if r.status == BookingRequest.Status.CONFIRMED]
    for req_obj in requests:
        # Только предупреждаем: в гостевом доме может быть несколько комнат.
        req_obj.is_busy = req_obj.status == BookingRequest.Status.NEW and any(
            req_obj.booking_object_id == other.booking_object_id and req_obj.overlaps(other) for other in confirmed
        )
    return render(request, "booking/my_panel.html", {"my_objects": objects, "requests": requests})


@login_required
def request_calendar(request, pk):
    """Подтверждённая поездка в календарь — гостю или владельцу."""
    req_obj = get_object_or_404(
        BookingRequest.objects.select_related("booking_object").filter(
            Q(tourist=request.user) | Q(booking_object__owner=request.user),
            status=BookingRequest.Status.CONFIRMED, check_in__isnull=False,
        ), pk=pk,
    )
    name = req_obj.booking_object.get_name(get_language())
    if req_obj.booking_object.owner_id == request.user.pk:
        title, contact = f"{req_obj.tourist_name} — {name}", req_obj.tourist_contact
    else:
        title, contact = name, req_obj.booking_object.phone
    return booking_calendar(req_obj, title=title, description="\n".join(filter(None, [contact, req_obj.notes])))


@login_required
@require_POST
def set_status(request, pk, status):
    """Подтверждение/отклонение новой заявки владельцем."""
    req_obj = get_object_or_404(
        BookingRequest.objects.select_related("booking_object"),
        pk=pk,
        booking_object__owner=request.user,
    )
    # Отменённую туристом заявку подтвердить уже нельзя.
    if status in {"confirmed", "rejected"} and req_obj.change_status(status, allowed_from=[BookingRequest.Status.NEW]):
        if req_obj.status == status:  # турист мог отменить заявку, пока владелец отвечал
            notify_tourist(req_obj, status == "confirmed", url_maker(request))
        messages.success(request, _("Заявка: %s.") % req_obj.get_status_display().lower())
    return redirect("booking:my_panel")
