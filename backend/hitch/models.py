"""Автостоп: путешественник ищет попутную машину, водитель предлагает подвезти.

Точного места человека на дороге сайт никому не показывает: видно только направление.
Номер машины и разговор открываются, когда согласились оба, а место встречи
человек сам отправляет в разговоре.
"""

from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.geo import haversine_km
from places.models import City, Place

WAIT_NOW = timedelta(hours=2)
KEEP = timedelta(days=30)  # потом объявление исчезает вместе с номерами машин
MAX_AHEAD_DAYS = 14
MAX_PEOPLE = 6
SHARE_LIFE = timedelta(hours=24)  # столько близкие видят поездку, если «доехал» так и не нажали


class Driver(models.Model):
    """Кто и на чём везёт. Без этой карточки просьбы пассажиров не видны."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="driver", verbose_name="водитель")
    car = models.CharField(max_length=80, verbose_name="машина и цвет")
    plate = models.CharField(max_length=16, verbose_name="номер машины")
    phone = models.CharField(max_length=40, verbose_name="телефон для модератора")
    is_woman = models.BooleanField(default=False, verbose_name="водитель — женщина")
    is_checked = models.BooleanField(
        default=False, verbose_name="проверен", help_text="Модератор поговорил с водителем и видел права. Копии не храним.",
    )
    rides = models.PositiveIntegerField(default=0, editable=False, verbose_name="скольких людей довёз")
    created_at = models.DateTimeField(auto_now_add=True)

    def can_take(self, post):
        """Просьбу «только женщина за рулём» видят лишь женщины, которых проверил модератор."""
        return not post.women_only or self.is_woman and self.is_checked

    class Meta:
        verbose_name = "водитель"
        verbose_name_plural = "водители"

    def __str__(self):
        return f"{self.user}: {self.car}"


class RideCredit(models.Model):
    """Водитель уже довёз этого человека. Кого именно, не храним: только отпечаток пары, чтобы не засчитать дважды."""

    driver = models.ForeignKey(Driver, on_delete=models.CASCADE, related_name="credits")
    mark = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["driver", "mark"], name="hitch_credit_once")]


class PostQuerySet(models.QuerySet):
    def active(self):
        return self.filter(expires_at__gt=timezone.now(), is_closed=False, author__is_active=True).filter(
            # Место могли скрыть или страну закрыть уже после публикации.
            Q(start_place=None) | Q(start_place__moderation_status=Place.ModerationStatus.PUBLISHED),
            Q(finish_place=None) | Q(finish_place__moderation_status=Place.ModerationStatus.PUBLISHED),
        )

    def for_reader(self, user):
        return self.active().exclude(author=user).exclude(
            author__blocks__whom=user,
        ).exclude(author__blocked_by__who=user)

    def with_stops(self):
        return self.select_related("start_city", "start_place", "finish_city", "finish_place", "author__driver")

    def with_seats(self):
        """Занятые места одним запросом на весь список."""
        return self.annotate(taken=Coalesce(Sum("matches__people", filter=Q(matches__status__in=HitchMatch.TOGETHER)), 0))


class HitchPost(models.Model):
    class Kind(models.TextChoices):
        NEED = "need", _("ищу машину")
        OFFER = "offer", _("могу подвезти")

    class Part(models.TextChoices):
        NOW = "now", _("прямо сейчас")
        MORNING = "morning", _("утром")
        DAY = "day", _("днём")
        EVENING = "evening", _("вечером")
        ANY = "any", _("в любое время")

    class Money(models.TextChoices):
        FREE = "free", _("бесплатно")
        SHARE = "share", _("поделим бензин")

    PART_ENDS = {Part.MORNING: time(12), Part.DAY: time(18)}

    kind = models.CharField(max_length=6, choices=Kind.choices, verbose_name="что")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hitch_posts", verbose_name="автор")
    start_city = models.ForeignKey(City, on_delete=models.CASCADE, null=True, blank=True, related_name="+", verbose_name="из города")
    start_place = models.ForeignKey(Place, on_delete=models.CASCADE, null=True, blank=True, related_name="+", verbose_name="от места")
    finish_city = models.ForeignKey(City, on_delete=models.CASCADE, null=True, blank=True, related_name="+", verbose_name="в город")
    finish_place = models.ForeignKey(Place, on_delete=models.CASCADE, null=True, blank=True, related_name="+", verbose_name="до места")
    day = models.DateField(verbose_name="день")
    part = models.CharField(max_length=8, choices=Part.choices, default=Part.NOW, verbose_name="время")
    people = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(MAX_PEOPLE)], verbose_name="человек или мест",
    )
    money = models.CharField(max_length=6, choices=Money.choices, default=Money.FREE, verbose_name="деньги")
    note = models.CharField(max_length=200, blank=True, verbose_name="подпись")
    women_only = models.BooleanField(default=False, verbose_name="только женщина за рулём")
    is_closed = models.BooleanField(default=False, verbose_name="закрыто")
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(db_index=True, verbose_name="показываем до")

    objects = PostQuerySet.as_manager()

    class Meta:
        ordering = ["expires_at"]
        verbose_name = "объявление автостопа"
        verbose_name_plural = "объявления автостопа"
        constraints = [
            models.CheckConstraint(condition=Q(start_city=None) ^ Q(start_place=None), name="hitch_one_start"),
            models.CheckConstraint(condition=Q(finish_city=None) ^ Q(finish_place=None), name="hitch_one_finish"),
        ]

    @property
    def start(self):
        return self.start_city or self.start_place

    @property
    def finish(self):
        return self.finish_city or self.finish_place

    def direction(self, language):
        return f"{self.start.get_name(language)} → {self.finish.get_name(language)}"

    def count_expiry(self):
        if self.part == self.Part.NOW:
            return self.created_at + WAIT_NOW
        end = self.PART_ENDS.get(self.part, time(23, 59))
        return timezone.make_aware(datetime.combine(self.day, end))

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = self.count_expiry()
        super().save(*args, **kwargs)

    @property
    def free_seats(self):
        """Сколько мест у водителя ещё свободно."""
        taken = self.__dict__.get("taken")
        if taken is None:
            taken = self.matches.filter(status__in=HitchMatch.TOGETHER).aggregate(n=Sum("people"))["n"] or 0
        return max(self.people - taken, 0)

    def __str__(self):
        return f"{self.get_kind_display()}: {self.direction('ru')}, {self.day:%d.%m.%Y}"


def point(stop):
    return float(stop.latitude), float(stop.longitude)


def is_on_way(outer, inner):
    """Лежит ли путь inner внутри пути outer. Меряем по прямой с запасом: дороги здесь петляют."""
    (a, b), (p, q) = [(point(start), point(finish)) for start, finish in (outer, inner)]
    whole = haversine_km(*a, *b)
    return haversine_km(*a, *p) + haversine_km(*p, *q) + haversine_km(*q, *b) <= whole * 1.25 + 15


class MatchQuerySet(models.QuerySet):
    def waiting_for(self, user):
        """Предложения, на которые человек ещё не ответил."""
        return self.filter(
            post__author=user, status=HitchMatch.Status.NEW, post__is_closed=False, post__expires_at__gt=timezone.now(),
        )


class HitchMatch(models.Model):
    """Предложение одного человека другому и сама поездка, если оба согласились."""

    class Status(models.TextChoices):
        NEW = "new", _("ждёт ответа")
        AGREED = "agreed", _("договорились")
        DECLINED = "declined", _("отказ")
        CANCELLED = "cancelled", _("отменена")
        BOARDED = "boarded", _("в пути")
        ARRIVED = "arrived", _("доехали")

    TOGETHER = [Status.AGREED, Status.BOARDED, Status.ARRIVED]

    post = models.ForeignKey(HitchPost, on_delete=models.CASCADE, related_name="matches", verbose_name="объявление")
    driver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hitch_drives", verbose_name="водитель")
    passenger = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hitch_rides", verbose_name="пассажир")
    people = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_PEOPLE)], verbose_name="человек")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW, verbose_name="состояние")
    # Снимок на момент согласия: если водитель потом сменит машину, у пассажира останется та, в которую он сел.
    car = models.CharField(max_length=80, blank=True, verbose_name="машина")
    plate = models.CharField(max_length=16, blank=True, verbose_name="номер")
    is_shared = models.BooleanField(default=False, verbose_name="видят близкие")
    created_at = models.DateTimeField(default=timezone.now)
    boarded_at = models.DateTimeField(null=True, blank=True, verbose_name="сел в машину")
    arrived_at = models.DateTimeField(null=True, blank=True, verbose_name="доехал")

    objects = MatchQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "поездка автостопом"
        verbose_name_plural = "поездки автостопом"
        constraints = [
            models.UniqueConstraint(fields=["post", "driver", "passenger"], name="hitch_match_once"),
            models.CheckConstraint(condition=~Q(driver=models.F("passenger")), name="hitch_two_people"),
        ]

    @property
    def is_waiting(self):
        """Ответить ещё можно: объявление открыто и время не вышло."""
        return self.status == self.Status.NEW and not self.post.is_closed and self.post.expires_at > timezone.now()

    @property
    def state(self):
        return _("уже не актуально") if self.status == self.Status.NEW and not self.is_waiting else self.get_status_display()

    def other(self, user):
        return self.passenger if user.pk == self.driver_id else self.driver

    def __str__(self):
        return f"{self.driver} → {self.passenger}: {self.post.direction('ru')}"
