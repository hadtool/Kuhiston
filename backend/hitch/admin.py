from django.contrib import admin

from .models import Driver, HitchPost


@admin.register(Driver)
class DriverAdmin(admin.ModelAdmin):
    list_display = ["user", "car", "plate", "phone", "is_woman", "is_checked", "rides"]
    list_editable = ["is_checked"]
    list_filter = ["is_checked", "is_woman"]
    list_select_related = ["user"]
    raw_id_fields = ["user"]
    search_fields = ["user__username", "plate", "phone"]


@admin.register(HitchPost)
class HitchPostAdmin(admin.ModelAdmin):
    """Кто с кем уехал, здесь не видно: при жалобе это приложено к ней."""

    list_display = ["day", "kind", "start_city", "start_place", "finish_city", "finish_place", "author", "note", "is_closed"]
    list_editable = ["is_closed"]
    list_filter = ["kind", "is_closed"]
    list_select_related = ["start_city", "start_place", "finish_city", "finish_place", "author"]
    raw_id_fields = ["author", "start_place", "finish_place"]
