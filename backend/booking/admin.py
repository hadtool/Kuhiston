from django.contrib import admin

from .models import BookingCategory, BookingObject, BookingRequest, GuestReview


@admin.register(BookingCategory)
class BookingCategoryAdmin(admin.ModelAdmin):
    list_display = ["name_ru", "name_en", "name_tg", "code", "position"]
    list_editable = ["position"]
    prepopulated_fields = {"code": ("name_ru",)}
    search_fields = ["name_ru", "name_en", "name_tg"]


@admin.register(BookingObject)
class BookingObjectAdmin(admin.ModelAdmin):
    list_display = [
        "name_ru",
        "category",
        "region",
        "owner",
        "moderation_status",
        "is_active",
        "is_promoted",
        "created_at",
    ]
    list_filter = ["moderation_status", "category", "region", "is_active", "is_promoted"]
    list_editable = ["moderation_status", "is_active", "is_promoted"]
    search_fields = ["name_ru", "name_en", "name_tg", "phone", "email"]
    autocomplete_fields = ["owner"]
    filter_horizontal = ["places"]
    fieldsets = (
        ("Название", {"fields": ("name_ru", "name_en", "name_tg")}),
        ("Описание", {"fields": ("description_ru", "description_en", "description_tg")}),
        ("Классификация", {"fields": ("category", "region", "places")}),
        ("Координаты", {"fields": ("latitude", "longitude"), "classes": ("wide",)}),
        ("Контакты", {"fields": ("phone", "has_whatsapp", "email", "website")}),
        ("Цена и фото", {"fields": ("price_from", "price_unit", "image")}),
        ("Владелец и статус", {"fields": ("owner", "moderation_status", "is_active", "is_promoted")}),
    )


@admin.register(GuestReview)
class GuestReviewAdmin(admin.ModelAdmin):
    list_display = ["request", "rating", "text", "is_hidden", "created_at"]
    list_editable = ["is_hidden"]
    list_filter = ["is_hidden", "rating"]
    list_select_related = ["request__booking_object"]
    readonly_fields = ["request", "created_at"]

    def has_add_permission(self, request):
        return False  # отзыв пишет гость, модератор только скрывает


class BookingRequestInline(admin.TabularInline):
    model = BookingRequest
    extra = 0
    readonly_fields = ["created_at"]


@admin.register(BookingRequest)
class BookingRequestAdmin(admin.ModelAdmin):
    list_display = ["booking_object", "tourist_name", "tourist_contact", "check_in", "check_out", "pay_on_site", "status", "created_at"]
    list_filter = ["status", "pay_on_site", "created_at"]
    list_editable = ["status"]
    search_fields = ["tourist_name", "tourist_contact", "booking_object__name_ru", "booking_object__name_en", "booking_object__name_tg"]
    autocomplete_fields = ["tourist"]
    date_hierarchy = "created_at"
    readonly_fields = ["created_at", "updated_at"]