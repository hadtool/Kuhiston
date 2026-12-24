"""Переписка при удалении аккаунта: разговоры исчезают у обоих, жалобы остаются модератору."""

from .models import Conversation


def forget(user):
    """Вызывать внутри транзакции до user.delete()."""
    Conversation.objects.of(user).delete()
