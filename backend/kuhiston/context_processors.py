from django.conf import settings
from django.urls import reverse, translate_url

from . import brand


def brand_context_processor(request):
    lang = getattr(request, "LANGUAGE_CODE", settings.LANGUAGE_CODE)
    return {
        "home_url": reverse("home"),
        "canonical": request.build_absolute_uri(request.path),
        # Адрес смены языка сам языка не имеет, и Django разбирает «next» как русский.
        "switch_next": translate_url(request.get_full_path(), settings.LANGUAGE_CODE),
        "alternates": [
            (code, request.build_absolute_uri(translate_url(request.path, code))) for code, _ in settings.LANGUAGES
        ],
        "donate_url": settings.DONATE_URL,
        "brand_name": brand.APP_NAME,
        "brand_tagline": brand.APP_TAGLINE.get(lang, brand.APP_TAGLINE.get("en", "")),
    }