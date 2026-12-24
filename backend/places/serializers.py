from rest_framework import serializers

from kuhiston.seasons import normalize_seasons, season_labels

from .models import Place, PlaceCategory, PlacePhoto, Region, Review


class PlaceCategorySerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()

    class Meta:
        model = PlaceCategory
        fields = ["code", "name"]

    def get_name(self, obj):
        return obj.get_name(self.context["language"])


class PlacePhotoSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()
    thumb_url = serializers.SerializerMethodField()
    caption = serializers.SerializerMethodField()
    credit = serializers.CharField(read_only=True)

    class Meta:
        model = PlacePhoto
        fields = ["id", "url", "thumb_url", "caption", "credit", "sort_order"]

    def get_url(self, obj):
        request = self.context.get("request")
        if obj.image and obj.image.name:
            return request.build_absolute_uri(obj.image.url) if request else obj.image.url
        return None

    def get_thumb_url(self, obj):
        request = self.context.get("request")
        if not obj.thumb:
            return None
        return request.build_absolute_uri(obj.thumb.url) if request else obj.thumb.url

    def get_caption(self, obj):
        lang = self.context["language"]
        return getattr(obj, f"caption_{lang}", "") or obj.caption_ru


class PlaceListSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    lat = serializers.SerializerMethodField()
    lng = serializers.SerializerMethodField()
    distance_km = serializers.SerializerMethodField()
    rating = serializers.FloatField(source="average_rating", read_only=True)
    category_code = serializers.CharField(source="category.code", read_only=True)
    region_code = serializers.CharField(source="region.code", read_only=True)
    season_codes = serializers.SerializerMethodField()
    names = serializers.SerializerMethodField()

    class Meta:
        model = Place
        fields = [
            "id", "name", "category", "category_code", "region_code", "lat", "lng", "elevation_m",
            "distance_km", "rating", "is_promoted", "season_codes", "names",
        ]

    def get_name(self, obj):
        return obj.get_name(self.context["language"])

    def get_category(self, obj):
        return obj.category.get_name(self.context["language"])

    def get_lat(self, obj):
        return float(obj.latitude)

    def get_lng(self, obj):
        return float(obj.longitude)

    def get_distance_km(self, obj):
        return obj.distance_km  # атрибут-аннотация, если передана точка

    def get_season_codes(self, obj):
        return normalize_seasons(obj.recommended_seasons)

    def get_names(self, obj):
        """Все языковые варианты — чтобы поиск на карте находил «Hisor» и «Ҳисор»."""
        return [obj.name_ru, obj.name_en, obj.name_tg]


class PlaceDetailSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    description = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    region = serializers.SerializerMethodField()
    lat = serializers.SerializerMethodField()
    lng = serializers.SerializerMethodField()
    distance_km = serializers.SerializerMethodField()
    rating = serializers.FloatField(source="average_rating", read_only=True)
    access_difficulty = serializers.SerializerMethodField()
    recommended_seasons = serializers.SerializerMethodField()
    opening_hours = serializers.CharField(source="get_opening_hours", read_only=True)
    currency = serializers.SerializerMethodField()
    season_codes = serializers.SerializerMethodField()
    category_code = serializers.CharField(source="category.code", read_only=True)
    region_code = serializers.CharField(source="region.code", read_only=True)
    url = serializers.CharField(source="get_absolute_url", read_only=True)
    photos = PlacePhotoSerializer(many=True, read_only=True)

    class Meta:
        model = Place
        fields = [
            "id",
            "name",
            "description",
            "category",
            "category_code",
            "region",
            "region_code",
            "url",
            "lat",
            "lng",
            "elevation_m",
            "visit_minutes",
            "opening_hours",
            "entrance_fee",
            "currency",
            "recommended_seasons",
            "season_codes",
            "access_difficulty",
            "rating",
            "reviews_count",
            "distance_km",
            "is_promoted",
            "photos",
        ]

    def get_name(self, obj):
        return obj.get_name(self.context["language"])

    def get_description(self, obj):
        return obj.get_description(self.context["language"])

    def get_category(self, obj):
        return obj.category.get_name(self.context["language"])

    def get_currency(self, obj):
        return obj.region.country.get_currency(self.context["language"])

    def get_region(self, obj):
        return obj.region.get_name(self.context["language"])

    def get_lat(self, obj):
        return float(obj.latitude)

    def get_lng(self, obj):
        return float(obj.longitude)

    def get_distance_km(self, obj):
        return obj.distance_km

    def get_access_difficulty(self, obj):
        return obj.get_access_difficulty_display()

    def get_recommended_seasons(self, obj):
        return season_labels(obj.recommended_seasons)

    def get_season_codes(self, obj):
        return normalize_seasons(obj.recommended_seasons)


class SimpleRoutePointSerializer(serializers.ModelSerializer):
    """Точка простого маршрута: расстояние от старта и между соседними точками."""

    name = serializers.SerializerMethodField()
    category = serializers.SerializerMethodField()
    lat = serializers.SerializerMethodField()
    lng = serializers.SerializerMethodField()
    distance_from_start_km = serializers.SerializerMethodField()
    leg_km = serializers.SerializerMethodField()

    class Meta:
        model = Place
        fields = ["id", "name", "category", "lat", "lng", "distance_from_start_km", "leg_km"]

    def get_name(self, obj):
        return obj.get_name(self.context["language"])

    def get_category(self, obj):
        return obj.category.get_name(self.context["language"])

    def get_lat(self, obj):
        return float(obj.latitude)

    def get_lng(self, obj):
        return float(obj.longitude)

    def get_distance_from_start_km(self, obj):
        return getattr(obj, "distance_from_start_km", None)

    def get_leg_km(self, obj):
        return getattr(obj, "leg_km", None)


class ReviewSerializer(serializers.ModelSerializer):
    """Отзыв туриста о месте (Этап 5)."""

    author = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = ["id", "author", "rating", "text", "created_at"]

    def get_author(self, obj):
        return obj.author.public_name if obj.author else ""


class RegionSerializer(serializers.ModelSerializer):
    """Регион для офлайн-скачивания (Этап 6)."""

    name = serializers.SerializerMethodField()
    places_count = serializers.SerializerMethodField()

    class Meta:
        model = Region
        fields = ["id", "code", "name", "places_count"]

    def get_name(self, obj):
        return obj.get_name(self.context["language"])

    def get_places_count(self, obj):
        annotated = getattr(obj, "published_count", None)
        return obj.places.published().count() if annotated is None else annotated
