"""Удаление аккаунта: убираем личное, но не ломаем чужие заявки и историю."""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from places.models import Place

from .models import BookingObject, BookingRequest, GuestReview
from .notify import notify_owner, notify_tourist

NOBODY = "—"


def delete_account(user, make_url):
    Status = BookingRequest.Status
    with transaction.atomic():
        # Блокируем объявления и заявки: ответ владельца или новая заявка не должны проскочить посередине.
        own_objects = list(BookingObject.objects.select_for_update().filter(owner=user).values_list("pk", flat=True))
        # Заявку с отзывом не трогаем: поездка состоялась, и отзыв должен остаться.
        ahead = Q(check_in=None) | Q(check_in__gte=timezone.localdate())
        open_requests = BookingRequest.objects.select_for_update(of=("self",)).filter(
            ahead, status__in=[Status.NEW, Status.CONFIRMED],
        ).exclude(pk__in=GuestReview.objects.values("request")).select_related("booking_object")
        cancelled = [r for r in open_requests.filter(tourist=user) if r.change_status(Status.CANCELLED, allowed_from=[r.status])]
        rejected = [
            r for r in open_requests.filter(booking_object__in=own_objects).exclude(tourist=user)
            if r.change_status(Status.REJECTED, allowed_from=[r.status])
        ]
        for request_obj in cancelled:  # письмо уйдёт уже без личных данных
            request_obj.tourist_name, request_obj.tourist_contact, request_obj.notes = NOBODY, NOBODY, ""
        user.booking_requests.update(tourist_name=NOBODY, tourist_contact=NOBODY, notes="")
        # Само объявление оставляем скрытым: вместе с ним пропали бы заявки и отзывы других людей.
        BookingObject.objects.filter(pk__in=own_objects).update(is_active=False, phone="", email="")
        Place.objects.filter(added_by=user).exclude(moderation_status=Place.ModerationStatus.PUBLISHED).delete()
        user.delete()
    for request_obj in cancelled:
        notify_owner(request_obj, "cancelled", make_url)
    for request_obj in rejected:
        notify_tourist(request_obj, False, make_url)
