from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext, gettext_noop
from django.utils.translation import gettext_lazy as _

from kuhiston.geo import NEAR_BORDER_KM, haversine_km, km_to_afghanistan

from .images import ThumbnailMixin


class CountryQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class Country(models.Model):
    """Страна. Всё, что от неё зависит, — данные, а не код: новую включают в админке."""

    code = models.SlugField(max_length=2, unique=True, verbose_name="код (ISO)")
    name_ru = models.CharField(max_length=80, verbose_name="название (ru)")
    name_en = models.CharField(max_length=80, verbose_name="название (en)")
    name_tg = models.CharField(max_length=80, verbose_name="название (tg)")
    currency_ru = models.CharField(max_length=20, verbose_name="валюта (ru)")
    currency_en = models.CharField(max_length=20, verbose_name="валюта (en)")
    currency_tg = models.CharField(max_length=20, verbose_name="валюта (tg)")
    emergency_phone = models.CharField(max_length=10, verbose_name="единый номер помощи")
    ambulance_phone = models.CharField(max_length=10, verbose_name="скорая")
    police_phone = models.CharField(max_length=10, verbose_name="милиция")
    fire_phone = models.CharField(max_length=10, verbose_name="пожарные")
    phone_prefix = models.CharField(max_length=4, verbose_name="телефонный код")
    is_active = models.BooleanField(
        default=False, verbose_name="открыта для туристов",
        help_text="Пока выключено, места, маршруты и объявления страны не видны нигде.",
    )
    position = models.PositiveSmallIntegerField(default=0, verbose_name="порядок сортировки")

    objects = CountryQuerySet.as_manager()

    class Meta:
        ordering = ["position", "name_ru"]
        verbose_name = "страна"
        verbose_name_plural = "страны"

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", "") or self.name_ru

    def get_currency(self, lang):
        return getattr(self, f"currency_{lang}", "") or self.currency_ru

    def __str__(self):
        return self.name_ru


class City(models.Model):
    """Город, из которого удобно начать поездку (список «Откуда стартуем»)."""

    country = models.ForeignKey(Country, on_delete=models.CASCADE, related_name="cities", verbose_name="страна")
    code = models.SlugField(max_length=40, unique=True, verbose_name="код")
    name_ru = models.CharField(max_length=80, verbose_name="название (ru)")
    name_en = models.CharField(max_length=80, verbose_name="название (en)")
    name_tg = models.CharField(max_length=80, verbose_name="название (tg)")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="широта")
    longitude = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="долгота")
    elevation_m = models.SmallIntegerField(null=True, blank=True, verbose_name="высота, м")
    position = models.PositiveSmallIntegerField(default=0, verbose_name="порядок сортировки")

    class Meta:
        ordering = ["country__position", "position", "name_ru"]
        verbose_name = "город старта"
        verbose_name_plural = "города старта"

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", "") or self.name_ru

    def __str__(self):
        return self.name_ru


class RegionQuerySet(models.QuerySet):
    def with_places(self):
        """Области открытых стран, в которых уже есть что посмотреть."""
        return self.filter(places__in=Place.objects.published()).exclude(code="").distinct()


class Region(models.Model):
    """Область страны.

    Нужна для офлайн-скачивания карт по регионам и организации волонтёров.
    """

    code = models.SlugField(max_length=40, unique=True, verbose_name="код")
    name_ru = models.CharField(max_length=120, verbose_name="название (ru)")
    name_en = models.CharField(max_length=120, verbose_name="название (en)")
    name_tg = models.CharField(max_length=120, verbose_name="название (tg)")
    country = models.ForeignKey(Country, on_delete=models.PROTECT, related_name="regions", verbose_name="страна")
    needs_permit = models.BooleanField(default=False, verbose_name="иностранцам нужен пропуск")
    position = models.PositiveSmallIntegerField(default=0, verbose_name="порядок сортировки")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = RegionQuerySet.as_manager()

    class Meta:
        ordering = ["country__position", "position", "name_ru"]
        verbose_name = "регион"
        verbose_name_plural = "регионы"

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", self.name_ru)

    def get_absolute_url(self):
        return reverse("places:region", args=[self.code])

    def __str__(self):
        return self.name_ru


class PlaceCategory(models.Model):
    """Категория места: историческое, культурное, природное, религиозное и т.д.

    Расширяемый список — новые категории добавляются без изменения кода.
    """

    code = models.SlugField(max_length=40, unique=True, verbose_name="код")
    name_ru = models.CharField(max_length=80, verbose_name="название (ru)")
    name_en = models.CharField(max_length=80, verbose_name="название (en)")
    name_tg = models.CharField(max_length=80, verbose_name="название (tg)")
    position = models.PositiveSmallIntegerField(default=0, verbose_name="порядок сортировки")

    class Meta:
        ordering = ["position", "name_ru"]
        verbose_name = "категория места"
        verbose_name_plural = "категории мест"

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", self.name_ru)

    def __str__(self):
        return self.name_ru


class PlaceQuerySet(models.QuerySet):
    def published(self):
        return self.filter(moderation_status=Place.ModerationStatus.PUBLISHED, region__country__is_active=True)

    def with_ratings(self):
        """Рейтинг и число отзывов одним запросом вместо двух на каждое место."""
        return self.annotate(
            rating_avg=models.Avg("reviews__rating"),
            rating_count=models.Count("reviews"),
        )


class Place(models.Model):
    """Достопримечательность (культурная, историческая, природная и т.д.).

    Поля — по разделу 5 PROJECT.md. Мультиязычные тексты хранятся отдельными
    колонками на язык (ru/en/tg), координаты — десятичными градусами.
    """

    class AccessDifficulty(models.TextChoices):
        EASY_WALK = "easy_walk", _("лёгкая пешая прогулка")
        NEED_OFFROAD = "need_offroad", _("нужен внедорожник")
        MOUNTAIN_HIKE = "mountain_hike", _("горный поход")
        OTHER = "other", _("другое")

    class ModerationStatus(models.TextChoices):
        PENDING = "pending", _("на проверке")
        PUBLISHED = "published", _("опубликовано")
        REJECTED = "rejected", _("отклонено")

    name_ru = models.CharField(max_length=200, verbose_name="название (ru)")
    name_en = models.CharField(max_length=200, blank=True, verbose_name="название (en)")
    name_tg = models.CharField(max_length=200, blank=True, verbose_name="название (tg)")

    description_ru = models.TextField(blank=True, verbose_name="описание (ru)")
    description_en = models.TextField(blank=True, verbose_name="описание (en)")
    description_tg = models.TextField(blank=True, verbose_name="описание (tg)")

    category = models.ForeignKey(
        PlaceCategory,
        on_delete=models.PROTECT,
        related_name="places",
        verbose_name="категория",
    )
    region = models.ForeignKey(
        Region,
        on_delete=models.PROTECT,
        related_name="places",
        verbose_name="регион",
    )

    latitude = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="широта")
    longitude = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="долгота")

    elevation_m = models.SmallIntegerField(null=True, blank=True, verbose_name="высота над уровнем моря, м")

    near_border = models.BooleanField(
        default=False, verbose_name="у афганской границы",
        help_text="Меньше 20 км до Афганистана: нужен пропуск, с дороги сходить нельзя.",
    )

    opening_hours = models.TextField(blank=True, verbose_name="часы работы")
    entrance_fee = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, verbose_name="входная цена, в валюте страны"
    )
    access_difficulty = models.CharField(
        max_length=20,
        choices=AccessDifficulty.choices,
        default=AccessDifficulty.EASY_WALK,
        verbose_name="сложность доступа",
    )
    visit_minutes = models.PositiveSmallIntegerField(
        default=90,
        validators=[MinValueValidator(10), MaxValueValidator(1440)],
        verbose_name="время на посещение, мин",
    )
    recommended_seasons = models.JSONField(
        default=list, blank=True, verbose_name="рекомендуемое время года"
    )

    moderation_status = models.CharField(
        max_length=20,
        choices=ModerationStatus.choices,
        default=ModerationStatus.PENDING,
        verbose_name="статус модерации",
    )
    moderation_note = models.CharField(
        max_length=500, blank=True, verbose_name="ответ волонтёру", help_text="Что исправить или почему отклонено. Волонтёр увидит это.",
    )
    is_promoted = models.BooleanField(default=False, verbose_name="продвижение в топе (Этап 7)")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="added_places",
        verbose_name="добавил (волонтёр)",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = PlaceQuerySet.as_manager()

    class Meta:
        ordering = ["-is_promoted", "name_ru"]
        verbose_name = "место"
        verbose_name_plural = "места"

    def get_name(self, lang):
        return getattr(self, f"name_{lang}", "") or self.name_ru

    def get_description(self, lang):
        return getattr(self, f"description_{lang}", "") or self.description_ru

    def get_coordinates(self):
        return (float(self.latitude), float(self.longitude))

    def get_absolute_url(self):
        return reverse("places:detail", args=[self.pk])

    def save(self, *args, **kwargs):
        # Отметка только ставится, но не снимается: лишнее предупреждение о минах лучше пропущенного.
        if not self.near_border and self.region.country.code == "tj":
            self.near_border = km_to_afghanistan(float(self.latitude), float(self.longitude)) < NEAR_BORDER_KM
            if self.near_border and kwargs.get("update_fields"):
                kwargs["update_fields"] = {*kwargs["update_fields"], "near_border"}
        super().save(*args, **kwargs)

    def json_ld(self, language, request):
        """Разметка schema.org: по ней поисковики показывают фото, рейтинг и точку на карте."""
        data = {
            "@type": "TouristAttraction",
            "name": self.get_name(language),
            "description": self.get_description(language),
            "url": request.build_absolute_uri(self.get_absolute_url()),
            "geo": {"@type": "GeoCoordinates", "latitude": float(self.latitude), "longitude": float(self.longitude)},
        }
        if self.elevation_m is not None:
            data["geo"]["elevation"] = self.elevation_m
        photos = [request.build_absolute_uri(photo.image.url) for photo in self.photos.all()]
        if photos:
            data["image"] = photos
        return data

    ALWAYS_OPEN = gettext_noop("Круглосуточно")

    def get_opening_hours(self):
        """Часы работы — одно поле на все языки; переводим единственное слово, что там встречается."""
        return gettext(self.ALWAYS_OPEN) if self.opening_hours.strip() == self.ALWAYS_OPEN else self.opening_hours

    @property
    def average_rating(self):
        if "rating_avg" in self.__dict__:  # аннотация из with_ratings()
            return self.rating_avg
        return self.reviews.aggregate(avg=models.Avg("rating"))["avg"]

    @property
    def reviews_count(self):
        if "rating_count" in self.__dict__:
            return self.rating_count
        return self.reviews.count()

    def distance_to(self, other):
        """Расстояние по прямой (хаверсин) до другого места, в км."""
        return haversine_km(*self.get_coordinates(), *other.get_coordinates())

    def __str__(self):
        return self.name_ru


class Review(models.Model):
    """Отзыв туриста о месте с оценкой 1–5.

    Автор — зарегистрированный пользователь (PROJECT.md раздел 3): регистрация
    нужна для отзывов. Отображение рейтинга на карточке — Этап 5.
    """

    place = models.ForeignKey(
        Place,
        on_delete=models.CASCADE,
        related_name="reviews",
        verbose_name="место",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviews",
        verbose_name="автор",
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        verbose_name="оценка (1–5)",
    )
    text = models.TextField(blank=True, verbose_name="текст отзыва")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rating__gte=1, rating__lte=5),
                name="review_rating_range",
            )
        ]
        verbose_name = "отзыв"
        verbose_name_plural = "отзывы"

    def __str__(self):
        return f"{self.place} — {self.rating}/5 ({self.author})"


class PlacePhoto(ThumbnailMixin, models.Model):
    """Фотографии места (несколько штук)."""

    place = models.ForeignKey(
        Place,
        on_delete=models.CASCADE,
        related_name="photos",
        verbose_name="место",
    )
    image = models.ImageField(upload_to="places/%Y/%m/", verbose_name="файл")
    thumb = models.ImageField(upload_to="places/thumbs/%Y/%m/", blank=True, editable=False, verbose_name="миниатюра")
    caption_ru = models.CharField(max_length=300, blank=True, verbose_name="подпись (ru)")
    caption_en = models.CharField(max_length=300, blank=True, verbose_name="подпись (en)")
    caption_tg = models.CharField(max_length=300, blank=True, verbose_name="подпись (tg)")
    # Для чужих фото со свободной лицензией автора и лицензию указывать обязательно.
    author = models.CharField(max_length=160, blank=True, verbose_name="автор")
    license = models.CharField(max_length=40, blank=True, verbose_name="лицензия")
    license_url = models.URLField(blank=True, verbose_name="ссылка на лицензию")
    source_url = models.URLField(max_length=500, blank=True, verbose_name="источник")
    sort_order = models.PositiveSmallIntegerField(default=0, verbose_name="порядок")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    @property
    def credit(self):
        return " · ".join(part for part in (self.author, self.license) if part)

    class Meta:
        ordering = ["sort_order", "id"]
        verbose_name = "фотография места"
        verbose_name_plural = "фотографии мест"

    def save(self, *args, **kwargs):
        self.prepare_image()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.place} — фото #{self.pk}"
