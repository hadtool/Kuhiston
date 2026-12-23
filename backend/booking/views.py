from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from places.models import Place

from .forms import BookingRequestForm
from .models import BookingCategory, BookingObject, BookingRequest


def object_list(request):
    """Список активных объектов бронирования (с фильтром по месту и категории)."""
    qs = BookingObject.objects.filter(is_active=True).select_related("category", "region").order_by("-is_promoted", "name_ru")
    place_id = request.GET.get("place", "")
    category = request.GET.get("category", "")
    place = None
    if place_id:
        place = Place.objects.published().filter(pk=place_id).first() if place_id.isdecimal() else None
        qs = qs.filter(places=place) if place else qs.none()
    if category:
        qs = qs.filter(category__code=category)
    categories = BookingCategory.objects.filter(booking_objects__is_active=True).distinct()
    return render(request, "booking/objects.html", {
        "objects": qs, "place": place, "categories": categories, "current_category": category,
    })


def object_detail(request, pk):
    """Карточка объекта бронирования + форма заявки (только для вошедших)."""
    obj = get_object_or_404(
        BookingObject.objects.select_related("category", "region"),
        pk=pk,
        is_active=True,
    )
    if request.method == "POST" and not request.user.is_authenticated:
        # PROJECT.md раздел 3: бронирование требует регистрации.
        return redirect_to_login(request.path, "users:login")
    form = BookingRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        request_obj = form.save(commit=False)
        request_obj.booking_object = obj
        request_obj.tourist = request.user
        request_obj.save()
        messages.success(request, _("Заявка отправлена! Владелец свяжется с вами."))
        return redirect("booking:my_requests")
    return render(request, "booking/object_detail.html", {
        "object": obj,
        "object_name": obj.get_name(get_language()),
        "places": obj.places.published(),
        "form": form,
    })


@login_required
def my_requests(request):
    """Заявки, которые отправил сам турист."""
    requests = request.user.booking_requests.select_related("booking_object", "booking_object__category")
    return render(request, "booking/my_requests.html", {"requests": requests})


@login_required
@require_POST
def cancel_request(request, pk):
    """Отмена своей заявки туристом."""
    req_obj = get_object_or_404(BookingRequest, pk=pk, tourist=request.user)
    if req_obj.status in {BookingRequest.Status.NEW, BookingRequest.Status.CONFIRMED}:
        req_obj.status = BookingRequest.Status.CANCELLED
        req_obj.save(update_fields=["status", "updated_at"])
        messages.success(request, _("Заявка отменена."))
    return redirect("booking:my_requests")


@login_required
def my_panel(request):
    """Личный кабинет владельца места: объекты и заявки на них."""
    objects = BookingObject.objects.filter(owner=request.user).select_related("category")
    requests = BookingRequest.objects.filter(booking_object__owner=request.user).select_related("booking_object")
    return render(request, "booking/my_panel.html", {"my_objects": objects, "requests": requests})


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
    if status in {"confirmed", "rejected"} and req_obj.status == BookingRequest.Status.NEW:
        req_obj.status = status
        req_obj.save(update_fields=["status", "updated_at"])
        messages.success(request, _("Заявка: %s.") % req_obj.get_status_display().lower())
    return redirect("booking:my_panel")
