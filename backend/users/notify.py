"""Письма о том, что с аккаунтом сделали что-то важное: по ним владелец заметит чужого."""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.utils import translation
from django.utils.translation import gettext as _

from kuhiston import brand

logger = logging.getLogger(__name__)


def warn_owner(user, event, address=None):
    address = address or user.email
    if not address or not settings.EMAIL_READY:
        return
    with translation.override(user.language):
        what = {
            "password": _("Пароль вашего аккаунта «%s» изменён."),
            "email": _("В вашем аккаунте «%s» указали другую почту."),
            "factor_on": _("В аккаунте «%s» включён вход с кодом из телефона."),
            "factor_off": _("В аккаунте «%s» выключен вход с кодом из телефона."),
            "backup": _("В аккаунт «%s» вошли по запасному коду."),
        }[event] % user.get_username()
        advice = _("Если это были не вы, сразу смените пароль и нажмите «Выйти на всех устройствах».")
        body = f"{what}\n\n{advice}"
        try:
            send_mail(_("%s: безопасность аккаунта") % brand.APP_NAME, body, None, [address])
        except Exception:  # сеть или провайдер почты: само действие уже выполнено
            logger.exception("Не удалось отправить письмо о безопасности")
