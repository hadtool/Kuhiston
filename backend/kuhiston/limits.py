"""Суточные ограничения на действия одного человека."""

from django.core.cache import cache
from django.utils import timezone


def spend(user, action, limit):
    """Не больше limit действий в сутки. Счётчик в кэше: точность до перезапуска здесь достаточна."""
    key = f"limit:{action}:{user.pk}:{timezone.localdate()}"
    cache.add(key, 0, 86400)
    return cache.incr(key) <= limit
