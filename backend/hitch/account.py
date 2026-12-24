"""Автостоп при удалении аккаунта: всё исчезает, но того, с кем договорились, предупреждаем."""

from django.db.models import Q

from .models import HitchMatch
from .notify import notify_cancelled


def forget(user):
    """Вызывать внутри транзакции до user.delete(). Возвращает отправку писем: её запускают после."""
    agreed = HitchMatch.objects.filter(Q(driver=user) | Q(passenger=user), status=HitchMatch.Status.AGREED)
    people = [match.other(user) for match in agreed.select_related("driver", "passenger")]

    def send(make_url):
        for person in people:
            notify_cancelled(person, make_url)
    return send
