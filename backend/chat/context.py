from django.utils.functional import SimpleLazyObject

from .models import Conversation


def unread(request):
    """Сколько разговоров с новыми сообщениями. Считаем, только если шаблон это показывает."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {"unread_chats": SimpleLazyObject(lambda: Conversation.objects.unread_by(user).count())}
