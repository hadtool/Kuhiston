from django.contrib import admin

from .models import RideLine, RideReport


@admin.register(RideLine)
class RideLineAdmin(admin.ModelAdmin):
    list_display = ["name_ru", "country", "position"]
    list_editable = ["position"]
    list_filter = ["country"]


@admin.register(RideReport)
class RideReportAdmin(admin.ModelAdmin):
    list_display = ["line", "travelled_on", "vehicle", "price", "departure", "comment", "is_hidden"]
    list_editable = ["is_hidden"]
    list_filter = ["is_hidden", "line"]
    list_select_related = ["line"]
    raw_id_fields = ["author"]
