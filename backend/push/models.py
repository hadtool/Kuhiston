"""Уведомления на телефон (Web Push).

Сервису браузера (Google, Mozilla, Apple) уходит пустой сигнал: ни имени, ни текста.
Что случилось, телефон спрашивает у нас сам, по своей сессии.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone


class Device(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="devices", verbose_name="человек")
    endpoint = models.URLField(max_length=600, unique=True, editable=False)
    # Телефон принадлежит сессии: человек вышел — уведомления сюда больше не идут.
    session_key = models.CharField(max_length=40, db_index=True, editable=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "телефон для уведомлений"
        verbose_name_plural = "телефоны для уведомлений"


class News(models.Model):
    """Последнее событие каждого вида. Подробностей нет: только вид и время."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="news")
    kind = models.CharField(max_length=20)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "kind"], name="one_news_per_kind")]
