"""Люди, которые зовут путешественников к себе бесплатно.

Адрес и телефон хозяина открываются только гостю, которого он сам принял.
"""

from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.demo import real_only
from places.models import City

MAX_NIGHTS = 14
BLIND_DAYS = 14  # столько отзыв ждёт ответного, чтобы никто не мстил за плохой


class HostQuerySet(models.QuerySet):
    def visible(self):
        return self.filter(
            real_only(), Q(owner__is_active=True) | Q(is_demo=True), moderation_status=Host.ModerationStatus.PUBLISHED,
            is_open=True, city__country__is_active=True,
        )


class Host(models.Model):
    class ModerationStatus(models.TextChoices):
        PENDING = "pending", _("на проверке")
        PUBLISHED = "published", _("опубликовано")
        REJECTED = "rejected", _("отклонено")

    class Household(models.TextChoices):
        FAMILY = "family", _("семья")
        WOMAN = "woman", _("женщина")
        MAN = "man", _("мужчина")

    class Offer(models.TextChoices):
        BED = "bed", _("ночлег")
        MEAL = "meal", _("ужин или чай")
        WALK = "walk", _("прогулка по округе")
        TALK = "talk", _("разговор и обмен языками")

    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="host", verbose_name="аккаунт",
    )
    name = models.CharField(max_length=80, verbose_name="имя")
    city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="hosts", verbose_name="город или ближайший к нему")
    household = models.CharField(max_length=10, choices=Household.choices, verbose_name="кто живёт дома")
    offers = models.JSONField(default=list, verbose_name="что предлагает")
    guests_max = models.PositiveSmallIntegerField(
        default=2, validators=[MinValueValidator(1), MaxValueValidator(10)], verbose_name="гостей, не больше",
    )
    languages = models.CharField(max_length=120, verbose_name="языки")
    about = models.TextField(max_length=2000, verbose_name="о себе и доме")
    address = models.CharField(max_length=300, verbose_name="адрес (виден только принятым гостям)")
    contact = models.CharField(max_length=200, verbose_name="контакт (виден только принятым гостям)")
    is_open = models.BooleanField(default=True, verbose_name="принимает гостей")
    moderation_status = models.CharField(
        max_length=20, choices=ModerationStatus.choices, default=ModerationStatus.PENDING, db_index=True,
        verbose_name="статус модерации", help_text="Публикуйте только после разговора с человеком по телефону.",
    )
    blocked = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="blocked_by_hosts", verbose_name="закрыл доступ")
    is_demo = models.BooleanField(default=False, verbose_name="выдуманный пример")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = HostQuerySet.as_manager()

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "хозяин"
        verbose_name_plural = "хозяева"

    @property
    def offer_labels(self):
        return [self.Offer(code).label for code in self.offers if code in self.Offer.values]

    def get_absolute_url(self):
        return reverse("hosting:detail", args=[self.pk])

    def __str__(self):
        return f"{self.name}, {self.city}"


class StayRequest(models.Model):
    class Status(models.TextChoices):
        NEW = "new", _("новая")
        ACCEPTED = "accepted", _("вас ждут")
        DECLINED = "declined", _("отклонена")
        CANCELLED = "cancelled", _("отменена")

    host = models.ForeignKey(Host, on_delete=models.CASCADE, related_name="requests", verbose_name="хозяин")
    guest = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="stay_requests", verbose_name="гость")
    name = models.CharField(max_length=80, verbose_name="имя")
    contact = models.CharField(max_length=200, verbose_name="контакт")
    arrive = models.DateField(verbose_name="приезд")
    nights = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(0), MaxValueValidator(MAX_NIGHTS)], verbose_name="ночей",
    )
    people = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(10)], verbose_name="сколько человек",
    )
    message = models.TextField(max_length=2000, verbose_name="о себе")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, verbose_name="статус")
    is_closed = models.BooleanField(default=False, verbose_name="контакты закрыты после жалобы")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "просьба о гостеприимстве"
        verbose_name_plural = "просьбы о гостеприимстве"

    @property
    def leave(self):
        return self.arrive + timedelta(days=self.nights)

    @property
    def is_ahead(self):
        return self.leave >= timezone.localdate()

    @property
    def contacts_open(self):
        """Адрес и телефон видны, пока встреча впереди и никто не пожаловался."""
        return self.status == self.Status.ACCEPTED and self.is_ahead and not self.is_closed

    @property
    def can_cancel(self):
        return self.status in (self.Status.NEW, self.Status.ACCEPTED) and self.is_ahead

    @property
    def can_review(self):
        return self.status == self.Status.ACCEPTED and self.arrive <= timezone.localdate()

    def change_status(self, status, *, allowed_from):
        """Меняет статус, только если за это время его не поменял другой человек."""
        changed = StayRequest.objects.filter(pk=self.pk, status__in=allowed_from).update(status=status, updated_at=timezone.now())
        self.refresh_from_db(fields=["status", "updated_at"])
        return bool(changed)

    def __str__(self):
        return f"{self.host}: {self.name}, {self.arrive:%d.%m.%Y}"


class StayReviewQuerySet(models.QuerySet):
    def visible(self):
        answer = StayReview.objects.filter(request=OuterRef("request")).exclude(author=OuterRef("author"))
        ripe = Q(created_at__lte=timezone.now() - timedelta(days=BLIND_DAYS))
        return self.filter(Exists(answer) | ripe, is_hidden=False)


class StayReview(models.Model):
    request = models.ForeignKey(StayRequest, on_delete=models.CASCADE, related_name="reviews", verbose_name="встреча")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="stay_reviews", verbose_name="автор")
    is_good = models.BooleanField(verbose_name="всё прошло хорошо")
    text = models.TextField(blank=True, max_length=1000, verbose_name="текст")
    is_hidden = models.BooleanField(default=False, verbose_name="скрыт модератором")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = StayReviewQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "отзыв о встрече"
        verbose_name_plural = "отзывы о встречах"
        constraints = [models.UniqueConstraint(fields=["request", "author"], name="one_stay_review_per_person")]


class StayReport(models.Model):
    """Жалоба. Видит её только модератор."""

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+", verbose_name="кто пожаловался",
    )
    host = models.ForeignKey(Host, on_delete=models.CASCADE, related_name="reports", verbose_name="хозяин")
    guest = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="stay_reports",
        verbose_name="гость, если жалуется хозяин",
    )
    text = models.TextField(max_length=2000, verbose_name="что случилось")
    is_done = models.BooleanField(default=False, verbose_name="разобрались")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["is_done", "-created_at"]
        verbose_name = "жалоба"
        verbose_name_plural = "жалобы"
