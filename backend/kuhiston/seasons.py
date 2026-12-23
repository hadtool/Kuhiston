"""Сезоны хранятся кодами, а показываются на языке пользователя."""

from django.utils.translation import gettext_lazy as _

SEASONS = [
    ("spring", _("весна")),
    ("summer", _("лето")),
    ("autumn", _("осень")),
    ("winter", _("зима")),
]
SEASON_LABELS = dict(SEASONS)

_ALIASES = {
    "весна": "spring", "лето": "summer", "осень": "autumn", "зима": "winter",
    "баҳор": "spring", "тобистон": "summer", "тирамоҳ": "autumn", "зимистон": "winter",
    "fall": "autumn",
}


def normalize_seasons(values):
    """Приводит список сезонов (коды или слова ru/tg) к кодам без повторов."""
    result = []
    for value in values or []:
        key = str(value).strip().casefold()
        code = _ALIASES.get(key, key)
        if code in SEASON_LABELS and code not in result:
            result.append(code)
    return result


def season_labels(values):
    return [str(SEASON_LABELS[code]) for code in normalize_seasons(values)]


def season_of_month(month):
    return ("winter", "spring", "summer", "autumn")[month % 12 // 3]


def is_good_month(values, month):
    """True — сезон подходит или у места нет ограничений по сезону."""
    codes = normalize_seasons(values)
    return not codes or season_of_month(month) in codes
