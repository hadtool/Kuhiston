"""Гостеприимство при удалении аккаунта: анкета и просьбы исчезают, но людей предупреждаем."""

from .models import StayRequest
from .notify import notify_guest, notify_host


def forget(user):
    """Вызывать внутри транзакции до user.delete(). Возвращает отправку писем: её запускают после."""
    Status = StayRequest.Status
    open_requests = StayRequest.objects.select_for_update(of=("self",)).filter(
        status__in=[Status.NEW, Status.ACCEPTED],
    ).select_related("host__owner", "guest")
    sent = [r for r in open_requests.filter(guest=user) if r.is_ahead]
    received = [r for r in open_requests.filter(host__owner=user) if r.is_ahead]

    def send(make_url):
        for request_obj in sent:
            notify_host(request_obj, True, make_url)
        for request_obj in received:
            notify_guest(request_obj, False, make_url)
    return send
