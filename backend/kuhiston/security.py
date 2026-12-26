"""Защита на входе: настоящий адрес посетителя, размер запроса, лишние возможности браузера."""

from django.conf import settings
from django.http import HttpResponse

# Восемь фотографий по 12 МБ и запас на поля формы. Больше не нужно ни одной странице.
MAX_BODY = 100 * 1024 * 1024
# Без входа фотографии не отправляет никто.
MAX_GUEST_BODY = 1024 * 1024


class ClientAddressMiddleware:
    """Кладёт в REMOTE_ADDR адрес посетителя, а не прокси. По нему считаются все ограничения.

    Render стоит за Cloudflare: адрес приходит в CF-Connecting-IP, и подделать его нельзя —
    Cloudflare перезаписывает заголовок. X-Forwarded-For прокси только дополняют, поэтому
    начало списка пишет сам посетитель, а конец — это адрес прокси, один на многих людей.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        address = ""
        if settings.BEHIND_CLOUDFLARE:
            address = request.META.get("HTTP_CF_CONNECTING_IP", "")
        if not address and not settings.DEBUG:
            address = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1]
        if address.strip():
            request.META["REMOTE_ADDR"] = address.strip()
        return self.get_response(request)


class BodyLimitMiddleware:
    """Отклоняет огромные запросы, не читая их: иначе они забили бы диск и память."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            size = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            size = 0
        limit = MAX_BODY if settings.SESSION_COOKIE_NAME in request.COOKIES else MAX_GUEST_BODY
        if size > limit:
            return HttpResponse("Request is too large", status=413, content_type="text/plain")
        return self.get_response(request)


class PermissionsPolicyMiddleware:
    """Местоположение нужно только нам, камера и остальное — никому."""

    POLICY = "geolocation=(self), camera=(), microphone=(), payment=(), usb=(), browsing-topics=()"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Permissions-Policy", self.POLICY)
        return response


def site_url(request, path):
    """Полный адрес для писем и сообщений. Заголовку Host верить нельзя: его пишет отправитель запроса."""
    return f"{request.scheme}://{settings.SITE_DOMAIN or request.get_host()}{path}"
