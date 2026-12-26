import base64
import json
import logging
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from urllib.error import HTTPError
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from django.conf import settings
from django.contrib.auth import HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.models import Session
from django.db import connection, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .models import Device, News

logger = logging.getLogger(__name__)

# Адрес присылает браузер, то есть кто угодно. Наш сервер ходит только к этим службам.
HOSTS = ("fcm.googleapis.com", ".push.services.mozilla.com", ".notify.windows.com", ".push.apple.com")
MAX_DEVICES = 5
TIMEOUT = 5
KEEP_SECONDS = 24 * 3600  # столько служба ждёт, пока телефон появится в сети: в горах связи нет часами
CURVE_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="push")


def is_push_service(endpoint):
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    known = any(host.endswith(name) if name.startswith(".") else host == name for name in HOSTS)
    return parts.scheme == "https" and port in (None, 443) and not parts.username and known


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@lru_cache(maxsize=2)
def _key(secret_key):
    """Подпись нашего сайта. Получаем её из ключа сервера, чтобы не заводить ещё один секрет."""
    number = int.from_bytes(salted_hmac("push.vapid", "v1", secret=secret_key, algorithm="sha512").digest())
    return ec.derive_private_key(number % (CURVE_ORDER - 1) + 1, ec.SECP256R1())


def public_key():
    point = _key(settings.SECRET_KEY).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
    )
    return _b64(point)


def _authorization(endpoint):
    """Заголовок VAPID (RFC 8292): служба видит, что сигнал послал тот же сайт, что и подписал телефон."""
    parts = urlsplit(endpoint)
    claims = {"aud": f"https://{parts.hostname}", "exp": int(time.time()) + 12 * 3600}
    if settings.SITE_DOMAIN:
        claims["sub"] = f"https://{settings.SITE_DOMAIN}"
    body = f"{_b64(json.dumps({'typ': 'JWT', 'alg': 'ES256'}).encode())}.{_b64(json.dumps(claims).encode())}"
    r, s = decode_dss_signature(_key(settings.SECRET_KEY).sign(body.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={body}.{_b64(r.to_bytes(32) + s.to_bytes(32))}, k={public_key()}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _knock(endpoint):
    """Пустой сигнал телефону. False — такого телефона больше нет."""
    request = urllib.request.Request(endpoint, data=b"", method="POST", headers={
        "Authorization": _authorization(endpoint), "TTL": str(KEEP_SECONDS), "Urgency": "high",
    })
    try:
        with _opener.open(request, timeout=TIMEOUT):
            return True
    except HTTPError as error:
        # 404 и 410 — уведомления отключили, 400 и 403 — подписка сделана под другим ключом сайта.
        return error.code not in {400, 403, 404, 410}
    except OSError:
        logger.warning("Служба уведомлений %s не ответила", urlsplit(endpoint).hostname)
        return True


def _knock_all(endpoints):
    gone = [endpoint for endpoint in endpoints if not _knock(endpoint)]
    if gone:
        try:
            Device.objects.filter(endpoint__in=gone).delete()
        finally:
            connection.close()  # своё соединение потока: Neon закроет его по простою, и следующий раз был бы сбой


def _live_endpoints(user):
    """Телефоны, где человек ещё не вышел. Сессия могла истечь сама или закрыться сменой пароля."""
    devices = list(Device.objects.filter(user=user).select_related("user"))
    if not devices:
        return []
    sessions = Session.objects.filter(session_key__in=[d.session_key for d in devices], expire_date__gt=timezone.now())
    opened = {session.session_key: session.get_decoded() for session in sessions}
    live, closed = [], []
    for device in devices:
        data = opened.get(device.session_key, {})
        is_live = data.get(SESSION_KEY) == str(user.pk) and constant_time_compare(
            data.get(HASH_SESSION_KEY, ""), device.user.get_session_auth_hash(),
        )
        (live if is_live else closed).append(device)
    if closed:
        Device.objects.filter(pk__in=[device.pk for device in closed]).delete()
    return [device.endpoint for device in live]


def tell(user, kind):
    """Сообщает человеку о событии. Не задерживает страницу и не может её сломать."""
    if not user:
        return
    endpoints = _live_endpoints(user)
    if not endpoints:
        return
    News.objects.update_or_create(user=user, kind=kind, defaults={"created_at": timezone.now()})
    transaction.on_commit(lambda: _pool.submit(_knock_all, endpoints))


def remember(request, endpoint):
    """Один телефон — один человек: новый вход забирает подписку себе."""
    Device.objects.update_or_create(
        endpoint=endpoint, defaults={"user": request.user, "session_key": request.session.session_key, "created_at": timezone.now()},
    )
    extra = Device.objects.filter(user=request.user).order_by("-created_at").values_list("pk", flat=True)[MAX_DEVICES:]
    Device.objects.filter(pk__in=list(extra)).delete()


def forget_this_device(sender=None, request=None, user=None, **kwargs):
    if request is not None and request.session.session_key:
        Device.objects.filter(session_key=request.session.session_key).delete()


def keep_only_this_device(request, old_key):
    """Остальные устройства вышли из аккаунта, а у этого сменился номер сессии."""
    Device.objects.filter(user=request.user).exclude(session_key=old_key).delete()
    Device.objects.filter(user=request.user).update(session_key=request.session.session_key)
