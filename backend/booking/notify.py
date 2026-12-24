"""Письма о заявках. Ошибка почты не должна сорвать саму заявку."""

import logging

from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.utils import translation
from django.utils.translation import gettext as _

from kuhiston import brand

logger = logging.getLogger(__name__)


def _send(address, subject, lines, request_obj):
    try:
        send_mail(subject, "\n".join(line for line in lines if line is not None), None, [address])
    except Exception:  # сеть, логин, лимит провайдера — заявка всё равно видна в кабинете
        logger.exception("Не удалось отправить письмо о заявке %s", request_obj.pk)


def _dates(request_obj):
    return " – ".join(day.strftime("%d.%m.%Y") for day in (request_obj.check_in, request_obj.check_out) if day)


def notify_owner(request_obj, panel_url):
    """Владельцу: пришла новая заявка."""
    obj = request_obj.booking_object
    address = obj.email or (obj.owner.email if obj.owner else "")
    if not address:
        return
    with translation.override(obj.owner.language if obj.owner else "ru"):
        _send(address, _("%s: новая заявка") % brand.APP_NAME, [
            obj.name_ru, _dates(request_obj), f"{request_obj.tourist_name}: {request_obj.tourist_contact}",
            request_obj.notes, "", _("Ответить на заявку:"), panel_url,
        ], request_obj)


def _tourist_address(request_obj):
    try:
        validate_email(request_obj.tourist_contact)
        return request_obj.tourist_contact
    except ValidationError:
        return request_obj.tourist.email if request_obj.tourist else ""


def notify_tourist(request_obj, requests_url):
    """Туристу: владелец ответил. Иначе он узнает об этом, только если сам зайдёт на сайт."""
    address = _tourist_address(request_obj)
    if not address:
        return
    obj = request_obj.booking_object
    language = request_obj.reply_language
    with translation.override(language):
        confirmed = request_obj.status == request_obj.Status.CONFIRMED
        _send(address, f"{brand.APP_NAME}: {request_obj.get_status_display()}", [
            obj.get_name(language), _dates(request_obj),
            _("Владелец подтвердил вашу заявку. Договоритесь с ним о деталях.") if confirmed
            else _("Владелец не сможет вас принять. Посмотрите другие предложения рядом."),
            obj.phone if confirmed else None, "", _("Ваши заявки:"), requests_url,
        ], request_obj)
