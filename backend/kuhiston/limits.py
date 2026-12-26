"""Ограничения частоты. Счётчики в кэше: точность до перезапуска здесь достаточна."""

import hashlib

from django.core.cache import cache
from django.utils import timezone


def spend(user, action, limit):
    """Не больше limit действий в сутки у одного человека."""
    return hit(f"{action}:{user.pk}:{timezone.localdate()}", limit, 86400)


def _key(name):
    return "limit:" + hashlib.sha256(str(name).encode()).hexdigest()


def hit(name, limit, seconds):
    """Засчитывает попытку. False — попыток за это время уже больше limit."""
    key = _key(name)
    cache.add(key, 0, seconds)
    try:
        return cache.incr(key) <= limit
    except ValueError:  # срок счётчика истёк между двумя строками
        cache.set(key, 1, seconds)
        return True


def take_back(name):
    """Возвращает попытку: она оказалась удачной."""
    try:
        cache.decr(_key(name))
    except ValueError:  # срок счётчика истёк
        pass


def forget(name):
    cache.delete(_key(name))


def often(request, action, limit, seconds=60):
    """True, если с этого адреса просят слишком часто."""
    return not hit(f"{action}|{request.META.get('REMOTE_ADDR', '')}", limit, seconds)
