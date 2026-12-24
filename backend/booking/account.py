"""Удаление аккаунта: убираем личное, но не ломаем чужие заявки и историю."""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from places.models import Place

from .models import BookingObject, BookingRequest
from .notify import notify_owner, notify_tourist

NOBODY = "—"


def delete_account(user, make_url):
    Status = BookingRequest.Status
    with transaction.atomic():
        ahead = Q(check_in=None) | Q(check_in__gte=timezone.localdate())
        sent = list(user.booking_requests.filter(ahead, status__in=[Status.NEW, Status.CONFIRMED]).select_related("booking_object"))
        cancelled = [r for r in sent if r.change_status(Status.CANCELLED, allowed_from=[r.status])]
        received = list(BookingRequest.objects.filter(
            ahead, booking_object__owner=user, status__in=[Status.NEW, Status.CONFIRMED],
        ).exclude(tourist=user).select_related("booking_object", "tourist"))
        rejected = [r for r in received if r.change_status(Status.REJECTED, allowed_from=[r.status])]
        user.booking_requests.update(tourist_name=NOBODY, tourist_contact=NOBODY, notes="")
        # Само объявление оставляем скрытым: вместе с ним пропали бы заявки и отзывы других людей.
        BookingObject.objects.filter(owner=user).update(is_active=False, phone="", email="")
        Place.objects.filter(added_by=user).exclude(moderation_status=Place.ModerationStatus.PUBLISHED).delete()
        user.delete()
    for request_obj in cancelled:
        notify_owner(request_obj, "cancelled", make_url)
    for request_obj in rejected:
        notify_tourist(request_obj, False, make_url)
