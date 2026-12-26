"""Письмо «вам написали». Текста сообщения в нём нет: почту читают и на чужих экранах."""

from datetime import timedelta

from django.utils import timezone, translation
from django.utils.translation import gettext as _

from booking.notify import send_letter
from kuhiston import brand
from push.service import tell

from .models import Member

ONLINE = timedelta(minutes=5)  # разговор открыт прямо сейчас: письмо лишнее


def notify_message(message, make_url):
    """Одно уведомление и одно письмо, пока человек не прочитал: дальше он увидит всё на сайте."""
    member = Member.objects.select_related("user").filter(
        conversation=message.conversation_id, is_notified=False,
    ).exclude(user=message.author_id).first()
    if not member:
        return
    if member.seen_at and member.seen_at > timezone.now() - ONLINE:
        return
    if not Member.objects.filter(pk=member.pk, is_notified=False).update(is_notified=True):
        return
    tell(member.user, "message")
    if not member.user.email:
        return
    with translation.override(member.user.language):
        send_letter(member.user.email, f"{brand.APP_NAME}: {_('вам написали')}", [
            _("Вам пришло сообщение. Прочитать и ответить:"), make_url("chat:list", member.user.language),
        ], message)
