"""Выдуманные примеры видны только на компьютере разработчика."""

from django.conf import settings
from django.db.models import Q


def real_only(field="is_demo"):
    """Условие для фильтра: на настоящем сайте примеров нет, даже если они случайно попали в базу."""
    return Q() if settings.DEBUG else Q(**{field: False})
