"""Письма об автостопе: без имён, телефонов и номеров машин, только ссылка в кабинет."""

from django.utils import translation
from django.utils.translation import gettext as _

from booking.notify import send_letter
from kuhiston import brand
from push.service import tell


def _send(person, subject, lines, make_url, source):
    """subject вызываем уже на языке получателя."""
    tell(person, "ride")
    if not person.email:
        return False
    with translation.override(person.language):
        return send_letter(person.email, f"{brand.APP_NAME}: {subject()}", [
            *lines, "", _("Подробности на сайте:"), make_url("hitch:mine", person.language),
        ], source)


def notify_match(match, person, is_agreed, make_url):
    subject = (lambda: _("вы договорились о поездке")) if is_agreed else (lambda: _("вам ответили про автостоп"))
    return _send(person, subject, [f"{match.post.direction(person.language)}, {match.post.day:%d.%m.%Y}"], make_url, match)


def notify_cancelled(person, make_url):
    return _send(person, lambda: _("поездка автостопом отменена"), [], make_url, person)
