"""Письма о заявках. Ошибка почты не должна сорвать саму заявку."""

import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.utils import translation
from django.utils.translation import gettext as _

from kuhiston import brand
from push.service import tell

logger = logging.getLogger(__name__)


def send_letter(address, subject, lines, request_obj):
    if not settings.EMAIL_READY:
        return False
    try:
        send_mail(subject, "\n".join(line for line in lines if line is not None), None, [address])
        return True
    except Exception:  # сеть, логин, лимит провайдера — заявка всё равно видна в кабинете
        logger.exception("Не удалось отправить письмо о заявке %s", request_obj.pk)
        return False


def _dates(request_obj):
    return " – ".join(day.strftime("%d.%m.%Y") for day in (request_obj.check_in, request_obj.check_out) if day)


def notify_owner(request_obj, event, make_url):
    """Владельцу: заявка пришла, турист напомнил о себе или передумал."""
    obj = request_obj.booking_object
    tell(obj.owner, "request")
    address = obj.email or (obj.owner.email if obj.owner else "")
    if not address:
        return False
    language = obj.owner.language if obj.owner else settings.LANGUAGE_CODE
    with translation.override(language):
        subject, action = {
            "new": (_("%s: новая заявка"), _("Ответить на заявку:")),
            "reminder": (_("%s: турист ждёт ответа"), _("Заявка без ответа больше суток. Подтвердите её или откажите:")),
            "cancelled": (_("%s: турист отменил заявку"), _("Эти даты снова свободны. Все заявки:")),
        }[event]
        return send_letter(address, subject % brand.APP_NAME, [
            obj.get_name(language), _dates(request_obj), f"{request_obj.tourist_name}: {request_obj.tourist_contact}",
            request_obj.notes, "", action, make_url("booking:my_panel", language),
        ], request_obj)


def _tourist_address(request_obj):
    try:
        validate_email(request_obj.tourist_contact)
        return request_obj.tourist_contact
    except ValidationError:
        return request_obj.tourist.email if request_obj.tourist else ""


def notify_tourist(request_obj, confirmed, make_url):
    """Туристу: владелец ответил. Иначе он узнает об этом, только если сам зайдёт на сайт."""
    tell(request_obj.tourist, "answer")
    address = _tourist_address(request_obj)
    if not address:
        return
    obj = request_obj.booking_object
    language = request_obj.reply_language
    with translation.override(language):
        # Ответ передают явно: за это время турист мог отменить заявку, и статус уже другой.
        status = request_obj.Status.CONFIRMED if confirmed else request_obj.Status.REJECTED
        send_letter(address, f"{brand.APP_NAME}: {status.label}", [
            obj.get_name(language), _dates(request_obj),
            _("Владелец подтвердил вашу заявку. Договоритесь с ним о деталях.") if confirmed
            else _("Владелец не сможет вас принять. Посмотрите другие предложения рядом."),
            obj.phone if confirmed else None, "", _("Ваши заявки:"), make_url("booking:my_requests", language),
        ], request_obj)
