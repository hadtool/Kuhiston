"""PWA: service worker, манифест, офлайн-страница, robots.txt.

Service worker отдаётся из корня: его область действия — папка, где он лежит.
Из /static/js/ он не управлял ни одной страницей, и офлайн не работал.
"""

import hashlib

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.utils.translation import get_language, override
from django.views.decorators.cache import never_cache

from . import brand

SHELL_ASSETS = [
    "css/fonts.css", "css/base.css", "css/page.css", "css/map.css",
    "js/app.js", "js/map.js", "js/plan.js", "js/place.js", "js/passport.js", "js/sos.js",
    "fonts/onest-latin.woff2", "fonts/onest-cyrillic.woff2", "fonts/onest-cyrillic-ext.woff2",
    "fonts/piazzolla-latin.woff2", "fonts/piazzolla-cyrillic.woff2", "fonts/piazzolla-cyrillic-ext.woff2",
    "img/icon-192.png",
]


@never_cache
def service_worker(request):
    assets = [static(path) for path in SHELL_ASSETS]
    # Офлайн-страница и SOS — сразу на всех языках. План и паспорт на своём языке
    # сохраняет сама страница (app.js), чтобы не качать лишнее.
    pages, offline_pages = [], {}
    for code, _name in settings.LANGUAGES:
        with override(code):
            offline_pages[code] = reverse("offline")
            pages += [offline_pages[code], reverse("sos"), reverse("before")]
    # Имена файлов содержат хэш содержимого: изменилась статика — сменилась версия.
    version = hashlib.sha256("|".join(assets + pages).encode()).hexdigest()[:12]
    return render(
        request, "sw.js",
        {"config": {
            "version": version, "assets": assets, "pages": pages, "offline_pages": offline_pages,
            "default_language": settings.LANGUAGE_CODE, "name": brand.APP_NAME,
        }},
        content_type="application/javascript",
    )


def manifest(request):
    language = get_language() or "ru"
    return JsonResponse({
        "name": brand.APP_NAME,
        "short_name": brand.APP_NAME,
        "description": brand.APP_TAGLINE.get(language, brand.APP_TAGLINE["en"]),
        "lang": language,
        "start_url": reverse("home") + "?source=app",
        "scope": "/",
        "display": "standalone",
        "background_color": "#fbf7ef",
        "theme_color": "#1a2740",
        "icons": [
            {"src": static("img/icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("img/icon-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": static("img/icon-maskable.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }, content_type="application/manifest+json")


def offline(request):
    return render(request, "offline.html")


def robots(request):
    lines = [
        "User-agent: *",
        "Disallow: /admin/",
        "Disallow: /push/",
        "Disallow: /b/",  # короткие адреса QR-кодов: робот накрутил бы счётчик
        # С любой языковой приставкой.
        "Disallow: /*api/",
        "Disallow: /*live/with/",
        "Disallow: /*live/return/",
        "Disallow: /*chat/",
        "Disallow: /*together/",
        "Disallow: /*hitch/mine/",
        "Disallow: /*booking/my/",
        "Disallow: /*booking/mine/",
        "Disallow: /*users/",
        f"Sitemap: {request.build_absolute_uri(reverse('sitemap'))}",
    ]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain")
