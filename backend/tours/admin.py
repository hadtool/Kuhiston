from django.contrib import admin

from .models import Agency, Tour, TourDeparture, TourRequest


@admin.register(Agency)
class AgencyAdmin(admin.ModelAdmin):
    list_display = ["name", "city", "phone", "license_number", "moderation_status", "is_verified", "is_demo"]
    list_editable = ["moderation_status", "is_verified"]
    list_filter = ["moderation_status", "is_verified", "is_demo", "city"]
    search_fields = ["name", "phone", "email"]
    raw_id_fields = ["owner"]


class DepartureInline(admin.TabularInline):
    model = TourDeparture
    extra = 0


@admin.register(Tour)
class TourAdmin(admin.ModelAdmin):
    list_display = ["name_ru", "agency", "days", "price", "currency", "moderation_status", "is_active", "is_promoted"]
    list_editable = ["moderation_status", "is_promoted"]
    list_filter = ["moderation_status", "is_active", "agency"]
    search_fields = ["name_ru", "name_en", "name_tg"]
    filter_horizontal = ["places"]
    inlines = [DepartureInline]


@admin.register(TourRequest)
class TourRequestAdmin(admin.ModelAdmin):
    list_display = ["tour", "tourist_name", "people", "start_date", "status", "created_at"]
    list_filter = ["status"]
    list_select_related = ["tour"]
    raw_id_fields = ["tour", "departure", "tourist"]
    # Подтверждает агентство: только там считаются свободные места.
    readonly_fields = ["tour", "departure", "start_date", "people", "status"]
