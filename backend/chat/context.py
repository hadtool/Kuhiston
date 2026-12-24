from django.utils.functional import SimpleLazyObject

from hitch.models import HitchMatch

from .models import Conversation


def unread(request):
    """Сколько разговоров с новыми сообщениями и предложений об автостопе. Считаем, только если шаблон это показывает."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {"unread_chats": SimpleLazyObject(lambda: Conversation.objects.unread_by(user).count() + HitchMatch.objects.waiting_for(user).count())}
