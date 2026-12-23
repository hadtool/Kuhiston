import re
from urllib.parse import quote

from django import template

register = template.Library()


@register.filter
def get_name(obj, lang):
    """Имя объекта на языке lang (метод get_name на модели)."""
    if hasattr(obj, "get_name"):
        return obj.get_name(lang)
    return str(obj)


@register.filter
def get_description(obj, lang):
    """Описание объекта на языке lang (метод get_description на модели)."""
    if hasattr(obj, "get_description"):
        return obj.get_description(lang)
    return ""


@register.filter
def whatsapp(phone, text=""):
    """Ссылка на чат WhatsApp или пустая строка, если это не номер с кодом страны."""
    digits = re.sub(r"\D", "", phone or "")
    if "@" in (phone or "") or not 10 <= len(digits) <= 15:
        return ""
    return f"https://wa.me/{digits}" + (f"?text={quote(str(text))}" if text else "")


@register.filter
def get_currency(country, lang):
    return country.get_currency(lang)
