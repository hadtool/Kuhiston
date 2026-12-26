"""Второй шаг входа: код из приложения (TOTP, RFC 6238) и запасные коды.

Сам секрет в базе не лежит: он получается из ключа сервера и случайной строки. Утечка
одной базы не даст войти. Если сменить DJANGO_SECRET_KEY, коды придётся подключить заново.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

from django.db import transaction
from django.db.models import F
from django.utils.crypto import constant_time_compare, salted_hmac

from kuhiston import brand

from .models import SecondFactor, User

STEP = 30
DIGITS = 6
DRIFT = 1  # часы телефона могут спешить или отставать на полминуты
BACKUP_CODES = 8


def new_salt():
    return secrets.token_urlsafe(24)


def secret_for(salt):
    return salted_hmac("users.second_factor", salt, algorithm="sha256").digest()[:20]


def as_text(salt):
    """Секрет для ввода руками, когда QR-код не прочитать."""
    return base64.b32encode(secret_for(salt)).decode()


def link_for(salt, username):
    label = quote(f"{brand.APP_NAME}:{username}")
    return f"otpauth://totp/{label}?{urlencode({'secret': as_text(salt), 'issuer': brand.APP_NAME})}"


def code_at(salt, step):
    digest = hmac.new(secret_for(salt), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 15
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def matching_step(salt, code, after=0):
    """Номер полуминуты, к которой подходит код, или None. after — уже использованный."""
    now = int(time.time()) // STEP
    for step in range(now - DRIFT, now + DRIFT + 1):
        if step > after and constant_time_compare(code_at(salt, step), code):
            return step
    return None


def _clean(code):
    return "".join(char for char in code.lower() if char.isalnum())


def _hash(code):
    return salted_hmac("users.backup_code", _clean(code), algorithm="sha256").hexdigest()


def enable(user, salt, step):
    """Включает второй шаг и возвращает запасные коды. Показать их можно только сейчас.

    None — его уже включили с другого устройства: те коды человек сохранил, менять их нельзя.
    """
    codes = [secrets.token_hex(5) for _ in range(BACKUP_CODES)]
    with transaction.atomic():
        User.objects.select_for_update().get(pk=user.pk)
        if SecondFactor.objects.filter(user=user).exists():
            return None
        SecondFactor.objects.create(user=user, salt=salt, last_step=step, backup_codes=[_hash(code) for code in codes])
    return [f"{code[:5]}-{code[5:]}" for code in codes]


def disable(users):
    """Выключает второй шаг. Все сессии закрываются: на потерянном телефоне вход мог остаться открытым."""
    with transaction.atomic():
        found = list(SecondFactor.objects.filter(user__in=users).values_list("user_id", flat=True))
        SecondFactor.objects.filter(user__in=found).delete()
        User.objects.filter(pk__in=found).update(session_epoch=F("session_epoch") + 1)
    return len(found)


def check(user, code):
    """Принимает код один раз: подсмотренный через плечо второй раз не сработает.

    Возвращает «app» или «backup» — каким кодом вошли, пустую строку — код не подошёл.
    """
    code = _clean(code)
    with transaction.atomic():
        factor = SecondFactor.objects.select_for_update().filter(user=user).first()
        if not factor or not code:
            return ""
        step = matching_step(factor.salt, code, after=factor.last_step)
        if step:
            factor.last_step, used = step, "app"
        elif _hash(code) in factor.backup_codes:
            factor.backup_codes.remove(_hash(code))
            used = "backup"
        else:
            return ""
        factor.save(update_fields=["last_step", "backup_codes"])
    return used
