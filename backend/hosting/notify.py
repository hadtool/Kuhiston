"""Письма о гостеприимстве. Адресов и телефонов в них нет: только ссылка на кабинет."""

from django.utils import translation
from django.utils.translation import gettext as _

from booking.notify import send_letter
from kuhiston import brand
from push.service import tell


def _send(person, subject, request_obj, make_url):
    """subject вызываем уже на языке получателя."""
    tell(person, "stay")
    if not person or not person.email:
        return False
    with translation.override(person.language):
        return send_letter(person.email, f"{brand.APP_NAME}: {subject()}", [
            f"{request_obj.arrive:%d.%m.%Y}", "", _("Подробности и контакты в кабинете:"), make_url("hosting:requests", person.language),
        ], request_obj)


def notify_host(request_obj, cancelled, make_url):
    subject = (lambda: _("гость отменил поездку")) if cancelled else (lambda: _("к вам просится гость"))
    return _send(request_obj.host.owner, subject, request_obj, make_url)


def notify_guest(request_obj, accepted, make_url):
    subject = (lambda: _("хозяин вас ждёт")) if accepted else (lambda: _("хозяин не сможет вас принять"))
    return _send(request_obj.guest, subject, request_obj, make_url)
