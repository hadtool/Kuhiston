"""Туры при удалении аккаунта: личное стираем, чужие заявки закрываем и предупреждаем людей."""

from django.db.models import Q
from django.utils import timezone

from .models import Agency, ModerationStatus, Tour, TourRequest
from .notify import notify_agency, notify_traveller

NOBODY = "—"


def forget(user):
    """Вызывать внутри транзакции. Возвращает отправку писем: её запускают после."""
    Status = TourRequest.Status
    agencies = list(Agency.objects.select_for_update().filter(owner=user).values_list("pk", flat=True))
    ahead = Q(start_date=None) | Q(start_date__gte=timezone.localdate())
    open_requests = TourRequest.objects.select_for_update(of=("self",)).filter(
        ahead, status__in=[Status.NEW, Status.CONFIRMED],
    ).select_related("tour__agency__owner", "tourist")
    sent = [r for r in open_requests.filter(tourist=user) if r.change_status(Status.CANCELLED, allowed_from=[r.status])]
    received = [
        r for r in open_requests.filter(tour__agency__in=agencies).exclude(tourist=user)
        if r.change_status(Status.REJECTED, allowed_from=[r.status])
    ]
    for request_obj in sent:
        request_obj.tourist_name = request_obj.tourist_contact = NOBODY
        request_obj.notes = ""
    user.tour_requests.update(tourist_name=NOBODY, tourist_contact=NOBODY, notes="")
    Tour.objects.filter(agency__in=agencies).update(is_active=False)
    Agency.objects.filter(pk__in=agencies).update(
        moderation_status=ModerationStatus.REJECTED, is_verified=False, phone="", email="", website="", license_number="",
    )

    def send(make_url):
        for request_obj in sent:
            notify_agency(request_obj, True, make_url)
        for request_obj in received:
            notify_traveller(request_obj, False, make_url)
    return send
