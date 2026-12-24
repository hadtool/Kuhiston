from django.contrib import admin

from kuhiston.moderation import check_place

from . import models


class PlacePhotoInline(admin.TabularInline):
    model = models.PlacePhoto
    extra = 1


class ReviewInline(admin.TabularInline):
    model = models.Review
    extra = 0
    readonly_fields = ["created_at", "updated_at"]


class CityInline(admin.TabularInline):
    model = models.City
    extra = 0


@admin.register(models.Country)
class CountryAdmin(admin.ModelAdmin):
    list_display = ["name_ru", "code", "currency_ru", "is_active", "position"]
    list_editable = ["is_active", "position"]
    inlines = [CityInline]


@admin.register(models.Region)
class RegionAdmin(admin.ModelAdmin):
    list_display = ["name_ru", "country", "code", "needs_permit", "position"]
    list_filter = ["country"]
    list_editable = ["position"]
    prepopulated_fields = {"code": ("name_ru",)}
    search_fields = ["name_ru", "name_en", "name_tg"]


@admin.register(models.PlaceCategory)
class PlaceCategoryAdmin(admin.ModelAdmin):
    list_display = ["name_ru", "name_en", "name_tg", "code", "position"]
    list_editable = ["position"]
    prepopulated_fields = {"code": ("name_ru",)}
    search_fields = ["name_ru", "name_en", "name_tg"]


@admin.register(models.Place)
class PlaceAdmin(admin.ModelAdmin):
    list_display = [
        "name_ru",
        "category",
        "region",
        "moderation_status",
        "is_promoted",
        "get_coordinates",
        "elevation_m",
        "added_by",
        "created_at",
    ]
    list_filter = ["category", "region", "moderation_status", "access_difficulty", "is_promoted"]
    list_editable = ["moderation_status", "is_promoted"]
    search_fields = ["name_ru", "name_en", "name_tg", "description_ru", "description_en", "description_tg"]
    autocomplete_fields = ["added_by"]
    date_hierarchy = "created_at"
    inlines = [PlacePhotoInline, ReviewInline]
    fieldsets = (
        ("Название", {"fields": ("name_ru", "name_en", "name_tg")}),
        ("Описание", {"fields": ("description_ru", "description_en", "description_tg")}),
        ("Классификация", {"fields": ("category", "region")}),
        ("Координаты", {"fields": ("latitude", "longitude", "elevation_m", "near_border"), "classes": ("wide",)}),
        ("Доступность", {"fields": ("opening_hours", "entrance_fee", "visit_minutes", "access_difficulty", "recommended_seasons")}),
        ("Модерация", {"fields": ("moderation_status", "moderation_note", "is_promoted", "added_by")}),
    )

    # Публикует и продвигает только администратор: иначе волонтёр с доступом в
    # админку одобрял бы собственные места в обход модерации.
    ADMIN_ONLY = ["moderation_status", "moderation_note", "is_promoted", "added_by"]

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        return fields if request.user.is_admin() else fields + self.ADMIN_ONLY

    def get_changelist_instance(self, request):
        changelist = super().get_changelist_instance(request)
        if not request.user.is_admin():
            changelist.list_editable = ()
        return changelist

    def save_model(self, request, obj, form, change):
        if not change and not obj.added_by_id:
            obj.added_by = request.user
        # Лёгкая модерация: если в текстах найдены запрещённые слова — отклоняем.
        if check_place(obj):
            obj.moderation_status = models.Place.ModerationStatus.REJECTED
        super().save_model(request, obj, form, change)


@admin.register(models.PlacePhoto)
class PlacePhotoAdmin(admin.ModelAdmin):
    list_display = ["place", "image", "sort_order", "uploaded_at"]
    list_editable = ["sort_order"]
    search_fields = ["place__name_ru", "place__name_en", "place__name_tg"]


@admin.register(models.Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ["place", "author", "rating", "created_at"]
    list_filter = ["rating", "created_at"]
    list_editable = ["rating"]
    search_fields = ["text", "place__name_ru", "place__name_en", "place__name_tg", "author__username"]
    autocomplete_fields = ["author"]
    readonly_fields = ["created_at", "updated_at"]
