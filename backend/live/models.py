"""Отметки «я здесь».

Все видят только, что в месте отметились пять и больше человек, и с задержкой:
по точке одного человека его можно найти и ограбить. Подробности видят лишь те,
кому человек сам дал тайную ссылку.
"""

import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from places.models import Place

KEEP = timedelta(days=7)
# На общей карте отметка видна не сразу и со случайной задержкой, часов: (от, до, когда исчезнет).
USUAL = (1, 3, 8)
# На Памире людей мало, поэтому позже, дольше и только областью.
REMOTE = (24, 36, 60)
LINK_LIFE = timedelta(days=30)


class CheckinQuerySet(models.QuerySet):
    def fresh(self):
        return self.filter(created_at__gte=timezone.now() - KEEP)

    def outdated(self):
        return self.filter(created_at__lt=timezone.now() - KEEP)


class Checkin(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="checkins", verbose_name="человек")
    place = models.ForeignKey(Place, on_delete=models.CASCADE, null=True, blank=True, related_name="checkins", verbose_name="место")
    # Точка с телефона: только для близких, в общую карту не попадает никогда.
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="широта")
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name="долгота")
    is_public = models.BooleanField(default=False, verbose_name="считать на общей карте")
    created_at = models.DateTimeField(default=timezone.now, db_index=True, verbose_name="когда")
    visible_from = models.DateTimeField(null=True, blank=True, editable=False)
    visible_until = models.DateTimeField(null=True, blank=True, editable=False, db_index=True)

    objects = CheckinQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "отметка"
        verbose_name_plural = "отметки"
        constraints = [
            models.CheckConstraint(
                condition=Q(place__isnull=False) | Q(latitude__isnull=False, longitude__isnull=False), name="checkin_has_a_point",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.is_public and not self.visible_from:
            first, last, end = REMOTE if self.place.region.needs_permit else USUAL
            minutes = 60 * first + secrets.randbelow(60 * (last - first) + 1)
            self.visible_from = self.created_at + timedelta(minutes=minutes)
            self.visible_until = self.created_at + timedelta(hours=end)
        super().save(*args, **kwargs)


def _token():
    return secrets.token_urlsafe(24)


class FamilyLink(models.Model):
    """Тайная ссылка для близких: без неё отметки человека не увидеть."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="family_link", verbose_name="человек")
    token = models.CharField(max_length=64, unique=True, default=_token, editable=False)
    expires_at = models.DateTimeField(verbose_name="работает до")

    class Meta:
        verbose_name = "ссылка для близких"
        verbose_name_plural = "ссылки для близких"
