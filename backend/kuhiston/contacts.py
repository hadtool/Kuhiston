"""Проверка контакта: по нему люди свяжутся друг с другом, поэтому он должен быть настоящим."""

import re

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.translation import gettext as _


def clean_contact(value):
    contact = value.strip()
    if re.fullmatch(r"@\w{4,32}", contact) or re.fullmatch(r"\+?[\d\s().-]+", contact) and len(re.sub(r"\D", "", contact)) >= 7:
        return contact
    try:
        validate_email(contact)
    except ValidationError:
        raise ValidationError(_("Укажите телефон, email или имя в Telegram, например @ivan.")) from None
    return contact
