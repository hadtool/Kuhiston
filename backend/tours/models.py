"""Туры турагентств. Денег сайт не берёт: турист оставляет заявку, агентство отвечает."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, OuterRef, Prefetch, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.demo import real_only
from places.images import ThumbnailMixin
from places.models import City, Place


class ModerationStatus(models.TextChoices):
    PENDING = "pending", _("на проверке")
    PUBLISHED = "published", _("опубликовано")
    REJECTED = "rejected", _("отклонено")


class AgencyQuerySet(models.QuerySet):
    def visible(self):
        return self.filter(
            real_only(), Q(owner=None) | Q(owner__is_active=True), moderation_status=ModerationStatus.PUBLISHED, city__country__is_active=True,
        )


class Agency(models.Model):
    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="agency", verbose_name="владелец",
    )
    name = models.CharField(max_length=200, verbose_name="название")
    description_ru = models.TextField(blank=True, verbose_name="описание (ru)")
    description_en = models.TextField(blank=True, verbose_name="описание (en)")
    description_tg = models.TextField(blank=True, verbose_name="описание (tg)")
    city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="agencies", verbose_name="город")
    phone = models.CharField(max_length=40, blank=True, verbose_name="телефон")
    has_whatsapp = models.BooleanField(default=False, verbose_name="WhatsApp на этом номере")
    email = models.EmailField(blank=True, verbose_name="email")
    website = models.URLField(blank=True, verbose_name="сайт")
    license_number = models.CharField(max_length=100, blank=True, verbose_name="номер лицензии")
    moderation_status = models.CharField(
        max_length=20, choices=ModerationStatus.choices, default=ModerationStatus.PENDING, db_index=True, verbose_name="статус модерации",
    )
    is_verified = models.BooleanField(
        default=False, verbose_name="документы проверены", help_text="Ставьте, только если сами видели лицензию и регистрацию фирмы.",
    )
    is_demo = models.BooleanField(default=False, verbose_name="выдуманный пример")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = AgencyQuerySet.as_manager()

    class Meta:
        ordering = ["-is_verified", "name"]
        verbose_name = "турагентство"
        verbose_name_plural = "турагентства"

    def get_description(self, lang):
        return getattr(self, f"description_{lang}", "") or self.description_ru

    def get_absolute_url(self):
        return reverse("tours:agency", args=[self.pk])

    def __str__(self):
        return self.name


class TourQuerySet(models.QuerySet):
    def visible(self):
        return self.filter(
            real_only("agency__is_demo"), Q(agency__owner=None) | Q(agency__owner__is_active=True), is_active=True, moderation_status=ModerationStatus.PUBLISHED,
            agency__moderation_status=ModerationStatus.PUBLISHED, agency__city__country__is_active=True,
        )

    def for_cards(self):
        ahead = TourDeparture.objects.filter(start_date__gte=timezone.localdate()).with_free_seats()
        return self.select_related("agency__city__country").prefetch_related(
            Prefetch("departures", queryset=ahead, to_attr="ahead"),
            Prefetch("places", queryset=Place.objects.published().prefetch_related("photos"), to_attr="stops"),
        )


class Tour(ThumbnailMixin, models.Model):
    class Currency(models.TextChoices):
        LOCAL = "", _("валюта страны")
        USD = "USD", "USD"
        EUR = "EUR", "EUR"

    agency = models.ForeignKey(Agency, on_delete=models.CASCADE, related_name="tours", verbose_name="агентство")
    name_ru = models.CharField(max_length=200, verbose_name="название (ru)")
    name_en = models.CharField(max_length=200, blank=True, verbose_name="название (en)")
    name_tg = models.CharField(max_length=200, blank=True, verbose_name="название (tg)")
    description_ru = models.TextField(blank=True, verbose_name="программа (ru)")
    description_en = models.TextField(blank=True, verbose_name="программа (en)")
    description_tg = models.TextField(blank=True, verbose_name="программа (tg)")
    included_ru = models.TextField(blank=True, verbose_name="что входит (ru)")
    included_en = models.TextField(blank=True, verbose_name="что входит (en)")
    included_tg = models.TextField(blank=True, verbose_name="что входит (tg)")
    days = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(60)], verbose_name="дней")
    price = models.DecimalField(max_digits=9, decimal_places=2, validators=[MinValueValidator(1)], verbose_name="цена с человека от")
    currency = models.CharField(max_length=3, choices=Currency.choices, blank=True, verbose_name="валюта")
    group_max = models.PositiveSmallIntegerField(
        default=8, validators=[MinValueValidator(1), MaxValueValidator(60)], verbose_name="человек в группе, не больше",
    )
    languages = models.CharField(max_length=120, blank=True, verbose_name="языки гида")
    places = models.ManyToManyField(Place, blank=True, related_name="tours", verbose_name="места")
    image = models.ImageField(upload_to="tours/%Y/%m/", blank=True, verbose_name="фото")
    thumb = models.ImageField(upload_to="tours/thumbs/%Y/%m/", blank=True, editable=False, verbose_name="миниатюра")
    is_active = models.BooleanField(default=True, verbose_name="продаётся")
    moderation_status = models.CharField(
        max_length=20, choices=ModerationStatus.choices, default=ModerationStatus.PENDING, db_index=True, verbose_name="статус модерации",
    )
    is_promoted = models.BooleanField(default=False, verbose_name="продвижение в топе")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TourQuerySet.as_manager()

    class Meta:
        ordering = ["-is_promoted", "-created_at"]
        verbose_name = "тур"
        verbose_name_plural = "туры"

    def save(self, *args, **kwargs):
        self.prepare_image()
        super().save(*args, **kwargs)

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", "") or self.name_ru

    def get_description(self, lang):
        return getattr(self, f"description_{lang}", "") or self.description_ru

    def get_included(self, lang):
        return getattr(self, f"included_{lang}", "") or self.included_ru

    def get_price(self, lang):
        return f"{self.price.normalize():f} {self.currency or self.agency.city.country.get_currency(lang)}"

    def get_absolute_url(self):
        return reverse("tours:detail", args=[self.pk])

    def free_on(self, date):
        """Свободные места на день. Выезда ещё нет — значит, одна группа. Вызывать, заблокировав тур."""
        departure = self.departures.filter(start_date=date).first() or TourDeparture(tour=self, start_date=date, seats=self.group_max)
        return departure.seats - departure.taken

    @property
    def place_with_photo(self):
        """Своего снимка нет: покажем фото первого места тура. Требует for_cards()."""
        return next((place for place in self.stops if place.photos.all()), None)

    @property
    def is_visible(self):
        return self.is_active and self.moderation_status == self.agency.moderation_status == ModerationStatus.PUBLISHED

    def __str__(self):
        return self.name_ru


class DepartureQuerySet(models.QuerySet):
    def with_free_seats(self):
        taken = TourRequest.objects.filter(
            tour=OuterRef("tour"), start_date=OuterRef("start_date"), status=TourRequest.Status.CONFIRMED,
        ).order_by().values("tour").annotate(n=Sum("people")).values("n")
        return self.annotate(free=F("seats") - Coalesce(Subquery(taken), 0))


class TourDeparture(models.Model):
    tour = models.ForeignKey(Tour, on_delete=models.CASCADE, related_name="departures", verbose_name="тур")
    start_date = models.DateField(verbose_name="дата выезда")
    seats = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(60)], verbose_name="мест всего")

    objects = DepartureQuerySet.as_manager()

    class Meta:
        ordering = ["start_date"]
        verbose_name = "дата выезда"
        verbose_name_plural = "даты выезда"
        constraints = [models.UniqueConstraint(fields=["tour", "start_date"], name="one_departure_per_day")]

    @property
    def taken(self):
        """Сколько мест уже обещано на этот день, в том числе тем, кто сам предложил дату."""
        promised = TourRequest.objects.filter(tour=self.tour, start_date=self.start_date, status=TourRequest.Status.CONFIRMED)
        return promised.aggregate(n=Sum("people"))["n"] or 0

    def clean(self):
        if not self.tour_id or not self.start_date or self.seats is None:
            return
        if self.seats > self.tour.group_max:
            raise ValidationError({"seats": _("В группу берут не больше %s человек.") % self.tour.group_max})
        if self.seats < self.taken:
            raise ValidationError({"seats": _("На этот день уже подтверждено человек: %s.") % self.taken})

    def __str__(self):
        return f"{self.tour}, {self.start_date:%d.%m.%Y}"


class TourRequest(models.Model):
    class Status(models.TextChoices):
        NEW = "new", _("новая")
        CONFIRMED = "confirmed", _("подтверждена")
        REJECTED = "rejected", _("отклонена")
        CANCELLED = "cancelled", _("отменена туристом")

    tour = models.ForeignKey(Tour, on_delete=models.CASCADE, related_name="requests", verbose_name="тур")
    departure = models.ForeignKey(
        TourDeparture, on_delete=models.SET_NULL, null=True, blank=True, related_name="requests", verbose_name="дата выезда",
    )
    tourist = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="tour_requests", verbose_name="турист",
    )
    tourist_name = models.CharField(max_length=200, verbose_name="имя")
    tourist_contact = models.CharField(max_length=200, verbose_name="контакт")
    people = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(60)], verbose_name="сколько человек",
    )
    # Дату копируем: агентство может удалить выезд, а турист должен помнить, на что записался.
    start_date = models.DateField(null=True, blank=True, verbose_name="желаемая дата")
    notes = models.TextField(blank=True, max_length=2000, verbose_name="комментарий")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, verbose_name="статус")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "заявка на тур"
        verbose_name_plural = "заявки на туры"

    @property
    def can_cancel(self):
        if self.status == self.Status.CONFIRMED:
            return not self.start_date or self.start_date >= timezone.localdate()
        return self.status == self.Status.NEW

    def change_status(self, status, *, allowed_from):
        """Меняет статус, только если за это время его не поменял другой человек."""
        changed = TourRequest.objects.filter(pk=self.pk, status__in=allowed_from).update(status=status, updated_at=timezone.now())
        self.refresh_from_db(fields=["status", "updated_at"])
        return bool(changed)

    def __str__(self):
        return f"{self.tour} — {self.tourist_name} ({self.get_status_display()})"
