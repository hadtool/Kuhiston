from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.geo import parse_pair

# Горная дорога меняется быстро: более старый отчёт показываем, но не как текущее состояние.
FRESH_DAYS = 14


class RoadSegment(models.Model):
    """Участок дороги, о котором путешественники сообщают друг другу."""

    country = models.ForeignKey(
        "places.Country", on_delete=models.CASCADE, related_name="roads", verbose_name="страна",
    )
    name_ru = models.CharField(max_length=160, verbose_name="название (ru)")
    name_en = models.CharField(max_length=160, verbose_name="название (en)")
    name_tg = models.CharField(max_length=160, verbose_name="название (tg)")
    position = models.PositiveSmallIntegerField(default=0, verbose_name="порядок сортировки")
    checkpoints = models.TextField(
        blank=True, verbose_name="контрольные точки",
        help_text="Точки на этой дороге через точку с запятой: 38.8287,68.8211; 39.0353,68.7747. "
                  "Если поездка проходит через любую из них, план предупредит о плохой дороге.",
    )

    class Meta:
        ordering = ["country__position", "position", "name_ru"]
        verbose_name = "участок дороги"
        verbose_name_plural = "участки дорог"

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", "") or self.name_ru

    def get_checkpoints(self):
        return [parse_pair(pair) for pair in self.checkpoints.split(";") if pair.strip()]

    def clean(self):
        try:
            self.get_checkpoints()
        except ValueError:
            raise ValidationError({"checkpoints": _("Не удалось прочитать координаты.")}) from None

    def __str__(self):
        return self.name_ru


class RoadReport(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", _("Проехать можно")
        HARD = "hard", _("Проехать трудно")
        CLOSED = "closed", _("Закрыто")

    segment = models.ForeignKey(RoadSegment, on_delete=models.CASCADE, related_name="reports", verbose_name="участок")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="road_reports", verbose_name="автор",
    )
    status = models.CharField(max_length=10, choices=Status.choices, verbose_name="состояние")
    travelled_on = models.DateField(verbose_name="день поездки")
    comment = models.CharField(max_length=500, blank=True, verbose_name="комментарий")
    is_hidden = models.BooleanField(default=False, verbose_name="скрыт модератором")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-travelled_on", "-created_at"]
        verbose_name = "отчёт о дороге"
        verbose_name_plural = "отчёты о дорогах"
        constraints = [
            # Поправил мнение в тот же день — обновляем, а не плодим записи.
            models.UniqueConstraint(fields=["segment", "author", "travelled_on"], name="one_road_report_per_day"),
        ]

    @property
    def is_fresh(self):
        return self.travelled_on >= timezone.localdate() - timedelta(days=FRESH_DAYS)

    def __str__(self):
        return f"{self.segment}: {self.get_status_display()} ({self.travelled_on:%d.%m.%Y})"
