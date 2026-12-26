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
from django.utils.translation import gettext_lazy as _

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


def keep_link(user, until):
    """Ссылка для близких, которая доживёт до нужного времени. Просроченную не оживляем, а выдаём новую."""
    now = timezone.now()
    FamilyLink.objects.filter(user=user, expires_at__lte=now).delete()
    FamilyLink.objects.get_or_create(user=user, defaults={"expires_at": max(now + LINK_LIFE, until)})
    FamilyLink.objects.filter(user=user, expires_at__lt=until).update(expires_at=until)


class SafeReturn(models.Model):
    """Контрольное время: человек обещал отметиться. Не отметился — близкие видят это по своей ссылке.

    Сайт сам никого не зовёт: фоновых задач на бесплатном сервере нет, и обещать это было бы опасно.
    """

    MAX_AHEAD = timedelta(days=30)
    KEEP_AFTER = timedelta(days=14)  # не отметился: сведения о маршруте ещё могут понадобиться спасателям

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="safe_return", verbose_name="человек")
    route = models.CharField(max_length=300, verbose_name="маршрут")
    signs = models.CharField(max_length=300, blank=True, verbose_name="приметы")
    due_at = models.DateTimeField(verbose_name="отметится до")
    back_at = models.DateTimeField(null=True, blank=True, verbose_name="отметился")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "контрольное время"
        verbose_name_plural = "контрольное время"

    @property
    def uid(self):
        """Номер вылазки для календаря: перенос срока его не меняет, новая вылазка получает новый."""
        return f"{self.user_id}-{int(self.created_at.timestamp())}"

    @property
    def is_overdue(self):
        return self.back_at is None and self.due_at < timezone.now()

    @classmethod
    def forget_old(cls):
        now = timezone.now()
        cls.objects.filter(Q(back_at__lt=now - KEEP) | Q(due_at__lt=now - cls.KEEP_AFTER)).delete()


class ResponderQuerySet(models.QuerySet):
    def active(self):
        return self.filter(
            until__gt=timezone.now(), user__is_active=True, place__moderation_status=Place.ModerationStatus.PUBLISHED,
            place__region__country__is_active=True,
        )

    def for_reader(self, user):
        """Кого показать этому человеку: без него самого и без тех, с кем они заблокировали друг друга."""
        return self.active().exclude(user=user).exclude(
            user__blocks__whom=user,
        ).exclude(user__blocked_by__who=user).select_related("place__region__country")

    def about(self, place):
        """Ответы о месте. Памир и граница сюда не попадают: иначе перебором мест можно узнать, где человек."""
        return self.active().filter(place=place, place__near_border=False, place__region__needs_permit=False)


class Responder(models.Model):
    """«Спросите меня»: человек сам согласился ответить на вопросы о месте и прислать фото.

    На общей карте отдельных людей по-прежнему нет. Здесь видно место, но не имя и не точка.
    """

    class When(models.TextChoices):
        NOW = "now", _("я сейчас там")
        RECENT = "recent", _("я был(а) там на днях")

    HOURS = [(3, _("3 часа")), (12, _("12 часов")), (24, _("сутки")), (72, _("три дня"))]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="responder", verbose_name="человек")
    place = models.ForeignKey(Place, on_delete=models.CASCADE, related_name="responders", verbose_name="место")
    when = models.CharField(max_length=8, choices=When.choices, default=When.RECENT, verbose_name="когда")
    note = models.CharField(max_length=160, blank=True, verbose_name="подпись")
    created_at = models.DateTimeField(default=timezone.now)
    until = models.DateTimeField(db_index=True, verbose_name="отвечает до")

    objects = ResponderQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "готов ответить с места"
        verbose_name_plural = "готовы ответить с места"

    @property
    def is_vague(self):
        """На Памире и у границы людей мало: называем только область и не говорим, что человек там сейчас."""
        return self.place.region.needs_permit or self.place.near_border

    def where(self, language):
        return (self.place.region if self.is_vague else self.place).get_name(language)

    @property
    def is_there_now(self):
        return self.when == self.When.NOW and not self.is_vague
