from django.contrib import admin

from .models import RoadReport, RoadSegment


@admin.register(RoadSegment)
class RoadSegmentAdmin(admin.ModelAdmin):
    list_display = ["name_ru", "country", "position"]
    list_editable = ["position"]
    list_filter = ["country"]


@admin.register(RoadReport)
class RoadReportAdmin(admin.ModelAdmin):
    list_display = ["segment", "status", "travelled_on", "author", "comment", "is_hidden"]
    list_editable = ["is_hidden"]
    list_filter = ["is_hidden", "status", "segment"]
    list_select_related = ["segment", "author"]
