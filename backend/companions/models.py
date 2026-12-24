"""Доска попутчиков: туристы делят внедорожник и дорогу."""

import re
from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from places.models import City
from trips.service import MAX_DAYS

MAX_ACTIVE = 3
REPORTS_TO_HIDE = 3
KEEP_DAYS = 30  # потом объявление с контактом удаляем совсем


class CompanionPostQuerySet(models.QuerySet):
    def active(self):
        return self.filter(start_date__gte=timezone.localdate(), author__is_active=True)

    def visible(self):
        return self.active().filter(is_hidden=False, start_city__country__is_active=True)

    def outdated(self):
        return self.filter(start_date__lt=timezone.localdate() - timedelta(days=KEEP_DAYS))


class CompanionPost(models.Model):
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="companion_posts", verbose_name="автор",
    )
    start_city = models.ForeignKey(City, on_delete=models.CASCADE, related_name="companion_posts", verbose_name="откуда")
    start_date = models.DateField(verbose_name="дата старта", db_index=True)
    days = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(MAX_DAYS)], verbose_name="дней",
    )
    seats = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(6)], verbose_name="сколько человек ищут",
    )
    note = models.CharField(max_length=500, verbose_name="комментарий")
    contact = models.CharField(max_length=200, verbose_name="контакт")
    plan_query = models.TextField(blank=True, verbose_name="параметры плана")
    is_hidden = models.BooleanField(default=False, verbose_name="скрыто модератором")
    reported_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="reported_companion_posts", verbose_name="кто пожаловался",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = CompanionPostQuerySet.as_manager()

    class Meta:
        ordering = ["start_date", "-created_at"]
        verbose_name = "поиск попутчиков"
        verbose_name_plural = "поиски попутчиков"

    @property
    def place_ids(self):
        found = re.search(r"(?:^|&)fixed=([\d,]+)", self.plan_query)
        return [int(pk) for pk in found[1].split(",") if pk] if found else []

    def __str__(self):
        return f"{self.start_city} {self.start_date:%d.%m.%Y}, {self.author}"
