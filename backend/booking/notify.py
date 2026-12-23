"""Письмо владельцу о новой заявке. Ошибка почты не должна сорвать саму заявку."""

import logging

from django.core.mail import send_mail
from django.utils.translation import gettext as _

from kuhiston import brand

logger = logging.getLogger(__name__)


def notify_owner(request_obj, panel_url):
    obj = request_obj.booking_object
    address = obj.email or (obj.owner.email if obj.owner else "")
    if not address:
        return
    dates = " – ".join(day.strftime("%d.%m.%Y") for day in (request_obj.check_in, request_obj.check_out) if day)
    lines = [
        obj.name_ru, dates, f"{request_obj.tourist_name}: {request_obj.tourist_contact}", request_obj.notes,
        "", _("Ответить на заявку:"), panel_url,
    ]
    try:
        send_mail(
            _("%s: новая заявка") % brand.APP_NAME, "\n".join(line for line in lines if line is not None), None, [address],
        )
    except Exception:  # сеть, логин, лимит провайдера — заявка всё равно видна в кабинете
        logger.exception("Не удалось отправить письмо о заявке %s", request_obj.pk)
