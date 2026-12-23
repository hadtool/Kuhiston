"""Язык первого визита.

Адреса без приставки — русские. Туриста с немецким или японским браузером с
главной ведём на английскую версию, но уже сделанный выбор не перебиваем.
"""

from django.conf import settings
from django.utils.translation.trans_real import parse_accept_lang_header

# Там, где русский обычно понятнее английского.
RUSSIAN_READERS = {"ru", "be", "uk", "kk", "ky", "uz", "tk", "hy", "az"}


def suggested_language(request):
    """Код языка для перехода с главной или None, если остаёмся на месте."""
    if request.LANGUAGE_CODE != settings.LANGUAGE_CODE or request.GET:
        return None
    if settings.LANGUAGE_COOKIE_NAME in request.COOKIES:
        return None
    if request.headers.get("Referer", "").startswith(f"{request.scheme}://{request.get_host()}/"):
        return None  # человек уже ходит по сайту на русском
    for code, _quality in parse_accept_lang_header(request.headers.get("Accept-Language", "")):
        base = code.split("-")[0]
        if base in RUSSIAN_READERS:
            return None
        if base == "tg":
            return "tg"
        if base != "*":
            return "en"
    return None  # поисковые роботы языка не присылают
