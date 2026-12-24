import re
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.geo import haversine_km
from places.images import ThumbnailMixin
from places.models import Place


class BookingCategory(models.Model):
    """Категория объекта бронирования: жильё, гид, транспорт, ресторан и т.д.

    Расширяемый список — новые категории добавляются без изменения кода.
    """

    code = models.SlugField(max_length=40, unique=True, verbose_name="код")
    name_ru = models.CharField(max_length=80, verbose_name="название (ru)")
    name_en = models.CharField(max_length=80, verbose_name="название (en)")
    name_tg = models.CharField(max_length=80, verbose_name="название (tg)")
    position = models.PositiveSmallIntegerField(default=0, verbose_name="порядок сортировки")

    class Meta:
        ordering = ["position", "name_ru"]
        verbose_name = "категория объекта бронирования"
        verbose_name_plural = "категории объектов бронирования"

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", self.name_ru)

    def __str__(self):
        return self.name_ru


class BookingObjectQuerySet(models.QuerySet):
    def with_ratings(self):
        shown = models.Q(requests__review__is_hidden=False, requests__status=BookingRequest.Status.CONFIRMED)
        return self.annotate(
            rating=models.Avg("requests__review__rating", filter=shown),
            reviews_count=models.Count("requests__review", filter=shown),
        )

    def visible(self):
        """То, что видят туристы: одобрено и не снято владельцем."""
        return self.filter(
            models.Q(owner=None) | models.Q(owner__is_active=True),
            is_active=True, moderation_status=BookingObject.ModerationStatus.PUBLISHED, region__country__is_active=True,
        )


class BookingObject(ThumbnailMixin, models.Model):
    """Объект бронирования: гостевой дом/отель, гид, транспорт, ресторан.

    Связан с местами (достопримечательностями) через M2M — один объект может
    обслуживать несколько мест. Категории — по PROJECT.md раздел 7.
    """

    class ModerationStatus(models.TextChoices):
        PENDING = "pending", _("на проверке")
        PUBLISHED = "published", _("опубликовано")
        REJECTED = "rejected", _("отклонено")

    class PriceUnit(models.TextChoices):
        PERSON_NIGHT = "person_night", _("с человека за ночь")
        ROOM_NIGHT = "room_night", _("за номер за ночь")
        DAY = "day", _("за день")
        TRIP = "trip", _("за поездку")
        PERSON = "person", _("с человека")

    name_ru = models.CharField(max_length=200, verbose_name="название (ru)")
    # Владелец пишет на одном языке, остальные может заполнить администратор.
    name_en = models.CharField(max_length=200, blank=True, verbose_name="название (en)")
    name_tg = models.CharField(max_length=200, blank=True, verbose_name="название (tg)")
    description_ru = models.TextField(blank=True, verbose_name="описание (ru)")
    description_en = models.TextField(blank=True, verbose_name="описание (en)")
    description_tg = models.TextField(blank=True, verbose_name="описание (tg)")

    category = models.ForeignKey(
        BookingCategory,
        on_delete=models.PROTECT,
        related_name="booking_objects",
        verbose_name="категория",
    )
    places = models.ManyToManyField(
        "places.Place",
        related_name="booking_objects",
        verbose_name="связанные места",
        blank=True,
    )
    region = models.ForeignKey(
        "places.Region",
        on_delete=models.PROTECT,
        related_name="booking_objects",
        verbose_name="регион",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_booking_objects",
        verbose_name="владелец",
    )

    latitude = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="широта")
    longitude = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="долгота")

    phone = models.CharField(max_length=40, blank=True, verbose_name="телефон")
    email = models.EmailField(blank=True, verbose_name="email")
    website = models.URLField(blank=True, verbose_name="сайт")

    has_whatsapp = models.BooleanField(default=False, verbose_name="WhatsApp на этом номере")
    price_from = models.DecimalField(
        max_digits=9, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(1)],
        verbose_name="цена от",
    )
    price_unit = models.CharField(max_length=20, choices=PriceUnit.choices, blank=True, verbose_name="за что цена")
    image = models.ImageField(upload_to="booking/%Y/%m/", blank=True, verbose_name="фото")
    thumb = models.ImageField(upload_to="booking/thumbs/%Y/%m/", blank=True, editable=False, verbose_name="миниатюра")

    is_active = models.BooleanField(default=True, verbose_name="активен")
    qr_visits = models.PositiveIntegerField(default=0, editable=False, verbose_name="переходы по QR-коду")
    moderation_status = models.CharField(
        max_length=20, choices=ModerationStatus.choices, default=ModerationStatus.PUBLISHED,
        db_index=True, verbose_name="статус модерации",
    )
    is_promoted = models.BooleanField(default=False, verbose_name="продвижение в топе")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = BookingObjectQuerySet.as_manager()

    class Meta:
        ordering = ["-is_promoted", "name_ru"]
        verbose_name = "объект бронирования"
        verbose_name_plural = "объекты бронирования"

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", "") or self.name_ru

    def get_description(self, lang):
        return getattr(self, f"description_{lang}", "") or self.description_ru

    def get_coordinates(self):
        return (float(self.latitude), float(self.longitude))

    def get_absolute_url(self):
        return reverse("booking:object_detail", args=[self.pk])

    @property
    def is_visible(self):
        return (
            self.is_active and self.moderation_status == self.ModerationStatus.PUBLISHED
            and self.region.country.is_active
        )

    def save(self, *args, **kwargs):
        self.prepare_image()
        if not self._state.adding and kwargs.get("update_fields") is None:
            # Пока форма была открыта, по QR-коду могли прийти гости: старым числом счётчик не затираем.
            kwargs["update_fields"] = {f.name for f in self._meta.concrete_fields if not f.primary_key} - {"qr_visits"}
        super().save(*args, **kwargs)

    def alternatives(self, limit=3):
        """Похожие предложения рядом: той же категории, ближайшие, не этого владельца."""
        same = BookingObject.objects.visible().with_ratings().filter(
            category=self.category_id, region__country=self.region.country_id,
        ).exclude(pk=self.pk).select_related("category", "region__country")
        if self.owner_id:
            same = same.exclude(owner=self.owner_id)
        here = self.get_coordinates()
        near = sorted(((haversine_km(*here, *other.get_coordinates()), other) for other in same), key=lambda row: row[0])
        return [other for distance, other in near if distance <= ALTERNATIVES_KM][:limit]

    def link_nearby_places(self):
        """Привязывает места поблизости: по ним объект находят на карте и в плане поездки."""
        # Гид и водитель работают на всю область, гостевой дом нужен рядом.
        radius = 150 if self.category.code in {"guide", "transport"} else 40
        here = self.get_coordinates()
        self.places.set([
            place for place in Place.objects.published().filter(region__country=self.region.country_id)
            if haversine_km(*here, *place.get_coordinates()) <= radius
        ])

    def __str__(self):
        return self.name_ru


class GuestReviewQuerySet(models.QuerySet):
    def visible(self):
        """Отменил заявку — отзыв о ней больше не показываем."""
        return self.filter(is_hidden=False, request__status=BookingRequest.Status.CONFIRMED)


class GuestReview(models.Model):
    """Отзыв о жилье или гиде. Оставить его может только тот, чью заявку владелец подтвердил."""

    request = models.OneToOneField(
        "BookingRequest", on_delete=models.CASCADE, related_name="review", verbose_name="заявка",
    )
    rating = models.PositiveSmallIntegerField(
        choices=[(n, "★" * n) for n in range(5, 0, -1)], verbose_name="оценка",
    )
    text = models.TextField(blank=True, max_length=2000, verbose_name="отзыв")
    is_hidden = models.BooleanField(default=False, verbose_name="скрыт модератором")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = GuestReviewQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "отзыв гостя"
        verbose_name_plural = "отзывы гостей"

    def __str__(self):
        return f"{self.request.booking_object}: {self.rating}/5"


REMIND_AFTER = timedelta(days=1)
ALTERNATIVES_KM = 150


class BookingRequest(models.Model):
    """Заявка на бронирование без онлайн-оплаты (PROJECT.md раздел 7).

    Турист оставляет заявку (даты, контакты), владелец объекта подтверждает или
    отклоняет её вручную. Онлайн-оплата — вне MVP.
    """

    class Status(models.TextChoices):
        NEW = "new", _("новая")
        CONFIRMED = "confirmed", _("подтверждена")
        REJECTED = "rejected", _("отклонена")
        CANCELLED = "cancelled", _("отменена туристом")

    booking_object = models.ForeignKey(
        BookingObject,
        on_delete=models.CASCADE,
        related_name="requests",
        verbose_name="объект бронирования",
    )
    tourist = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_requests",
        verbose_name="турист",
    )
    tourist_name = models.CharField(max_length=200, verbose_name="имя туриста")
    tourist_contact = models.CharField(max_length=200, verbose_name="контакт туриста (телефон/email)")
    check_in = models.DateField(null=True, blank=True, verbose_name="дата заезда")
    check_out = models.DateField(null=True, blank=True, verbose_name="дата выезда")
    notes = models.TextField(blank=True, verbose_name="комментарий")
    pay_on_site = models.BooleanField(default=False, verbose_name="оплата на месте")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
        verbose_name="статус",
    )
    answered_at = models.DateTimeField(null=True, blank=True, editable=False, verbose_name="когда ответил владелец")
    reminded_at = models.DateTimeField(null=True, blank=True, editable=False, verbose_name="когда турист напомнил")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "заявка на бронирование"
        verbose_name_plural = "заявки на бронирование"

    def save(self, *args, **kwargs):
        if self.answered_at is None and self.status in {self.Status.CONFIRMED, self.Status.REJECTED}:
            self.answered_at = timezone.now()  # статус сменили в админке
        super().save(*args, **kwargs)

    def change_status(self, status, *, allowed_from):
        """Меняет статус, только если за это время его не поменял другой человек."""
        now = timezone.now()
        values = {"status": status, "updated_at": now}
        if status in {self.Status.CONFIRMED, self.Status.REJECTED}:
            values["answered_at"] = now
        changed = BookingRequest.objects.filter(pk=self.pk, status__in=allowed_from).update(**values)
        self.refresh_from_db(fields=list(values))
        return bool(changed)

    @property
    def stay(self):
        """(первый день, день после последнего) или None. День выезда свободен для следующего гостя."""
        if not self.check_in:
            return None
        return self.check_in, max(self.check_out or self.check_in, self.check_in + timedelta(days=1))

    def overlaps(self, other):
        return bool(self.stay and other.stay and self.stay[0] < other.stay[1] and other.stay[0] < self.stay[1])

    @property
    def can_review(self):
        """Поездка уже началась: до этого гостю нечего рассказать. Себе отзыв не пишут."""
        started = self.check_in or (self.answered_at and timezone.localdate(self.answered_at) + timedelta(days=1))
        return bool(
            self.status == self.Status.CONFIRMED and started and started <= timezone.localdate()
            and self.tourist_id != self.booking_object.owner_id and not hasattr(self, "review")
        )

    @property
    def can_cancel(self):
        """Состоявшуюся поездку не отменяют: вместе с ней пропал бы отзыв."""
        if hasattr(self, "review"):
            return False
        if self.status == self.Status.CONFIRMED:
            return not self.check_in or self.check_in >= timezone.localdate()
        return self.status == self.Status.NEW

    @property
    def needs_alternatives(self):
        """Отказ или молчание больше суток, а дата ещё не прошла."""
        if self.check_in and self.check_in < timezone.localdate():
            return False
        silent = self.status == self.Status.NEW and self.created_at < timezone.now() - REMIND_AFTER
        return silent or self.status == self.Status.REJECTED

    @property
    def plan_query(self):
        """Параметр ?plan= из ссылки на план в комментарии: новую заявку не придётся собирать заново."""
        found = re.search(r"/plan/\?(\S+)", self.notes)
        return "?" + urlencode({"plan": found[1]}) if found else ""

    @property
    def can_remind(self):
        """Владелец молчит больше суток: турист может напомнить о себе, но только один раз."""
        return (
            self.status == self.Status.NEW and self.reminded_at is None
            and self.created_at < timezone.now() - REMIND_AFTER
        )

    @property
    def reply_language(self):
        return self.tourist.language if self.tourist else settings.LANGUAGE_CODE

    def __str__(self):
        return f"{self.booking_object} — {self.tourist_name} ({self.get_status_display()})"
