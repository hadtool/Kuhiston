"""Общие такси: расписания у них нет, поэтому цену и место отправления рассказывают те, кто ехал."""

from datetime import timedelta
from statistics import median

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

FRESH_DAYS = 180  # цены меняются медленнее, чем дороги


class RideLine(models.Model):
    country = models.ForeignKey("places.Country", on_delete=models.CASCADE, related_name="ride_lines", verbose_name="страна")
    name_ru = models.CharField(max_length=160, verbose_name="название (ru)")
    name_en = models.CharField(max_length=160, verbose_name="название (en)")
    name_tg = models.CharField(max_length=160, verbose_name="название (tg)")
    position = models.PositiveSmallIntegerField(default=0, verbose_name="порядок сортировки")

    class Meta:
        ordering = ["country__position", "position", "name_ru"]
        verbose_name = "направление"
        verbose_name_plural = "направления"

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", "") or self.name_ru

    def __str__(self):
        return self.name_ru


class RideReport(models.Model):
    class Vehicle(models.TextChoices):
        CAR = "car", _("легковая")
        JEEP = "jeep", _("внедорожник")
        VAN = "van", _("маршрутка")

    line = models.ForeignKey(RideLine, on_delete=models.CASCADE, related_name="reports", verbose_name="направление")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ride_reports", verbose_name="автор")
    travelled_on = models.DateField(verbose_name="день поездки")
    vehicle = models.CharField(max_length=10, choices=Vehicle.choices, verbose_name="машина")
    price = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(100000)], verbose_name="цена за место, в валюте страны",
    )
    departure = models.CharField(max_length=160, verbose_name="откуда отправлялась")
    waited = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(1440)], verbose_name="сколько ждали, пока наберётся, мин",
    )
    hours = models.DecimalField(
        max_digits=4, decimal_places=1, validators=[MinValueValidator(0.5), MaxValueValidator(48)], verbose_name="часов в пути",
    )
    comment = models.CharField(max_length=500, blank=True, verbose_name="комментарий")
    is_hidden = models.BooleanField(default=False, verbose_name="скрыт модератором")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-travelled_on", "-created_at"]
        verbose_name = "рассказ о поездке"
        verbose_name_plural = "рассказы о поездках"
        constraints = [models.UniqueConstraint(fields=["line", "author", "travelled_on"], name="one_ride_report_per_day")]

    def __str__(self):
        return f"{self.line}: {self.price} ({self.travelled_on:%d.%m.%Y})"


def fresh_since():
    return timezone.localdate() - timedelta(days=FRESH_DAYS)


def summary(reports):
    """Обычная цена, время в пути и ожидание. Медиана: одна ошибка или завышенная цена её не сдвинет."""
    if not reports:
        return None
    waits = [report.waited for report in reports if report.waited is not None]
    prices = [report.price for report in reports]
    return {
        "count": len(reports), "price": round(median(prices)), "price_min": min(prices), "price_max": max(prices),
        "hours": round(median(float(report.hours) for report in reports), 1), "waited": round(median(waits)) if waits else None,
    }
