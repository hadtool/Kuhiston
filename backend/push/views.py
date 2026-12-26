from datetime import timedelta

from django.contrib.staticfiles.storage import staticfiles_storage
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from kuhiston import brand

from . import service
from .kinds import KINDS
from .models import Device, News

FRESH = timedelta(days=1)


@require_GET
@never_cache
def latest(request):
    """Service worker спрашивает, что нового. Текста сообщений и имён здесь нет: экран видят и чужие.

    Отдаём все свежие события: пока телефон был без связи, их могло накопиться несколько.
    Какие уже показаны, помнит сам телефон.
    """
    news = News.objects.filter(user=request.user, created_at__gt=timezone.now() - FRESH) if request.user.is_authenticated else []
    language = request.user.language if request.user.is_authenticated else translation.get_language()
    with translation.override(language):
        found = [(item.kind, item.created_at.timestamp(), *KINDS[item.kind]) for item in news if item.kind in KINDS]
        return JsonResponse({"news": [{
            "title": str(title), "body": _("Откройте %s, чтобы прочитать.") % brand.APP_NAME, "at": at,
            "url": reverse(page), "tag": kind, "icon": staticfiles_storage.url("img/icon-192.png"),
        } for kind, at, title, page in found or [("news", 0, _("Есть новости"), "more")]]})


@require_GET
@never_cache
def key(request):
    return JsonResponse({"key": service.public_key()})


@require_POST
def save(request):
    if not request.user.is_authenticated:
        return JsonResponse({}, status=401)
    endpoint = request.POST.get("endpoint", "")
    if len(endpoint) > 600 or not service.is_push_service(endpoint):
        return JsonResponse({}, status=400)
    service.remember(request, endpoint)
    return JsonResponse({"ok": True})


@require_POST
def remove(request):
    if request.user.is_authenticated:
        Device.objects.filter(user=request.user, endpoint=request.POST.get("endpoint", "")).delete()
    return JsonResponse({"ok": True})
