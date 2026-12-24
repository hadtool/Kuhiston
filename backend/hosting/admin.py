from django.contrib import admin

from .models import Host, StayReport, StayRequest, StayReview


@admin.register(Host)
class HostAdmin(admin.ModelAdmin):
    list_display = ["name", "city", "household", "moderation_status", "is_open", "open_reports", "is_demo"]
    list_editable = ["moderation_status"]
    list_filter = ["moderation_status", "is_open", "city", "is_demo"]
    search_fields = ["name", "contact"]
    raw_id_fields = ["owner", "blocked"]

    @admin.display(description="жалобы")
    def open_reports(self, host):
        return host.reports.filter(is_done=False).count() or ""


@admin.register(StayReport)
class StayReportAdmin(admin.ModelAdmin):
    list_display = ["host", "guest", "author", "text", "is_done", "created_at"]
    list_editable = ["is_done"]
    list_filter = ["is_done"]
    list_select_related = ["host__city", "guest", "author"]
    raw_id_fields = ["host", "guest", "author"]


@admin.register(StayReview)
class StayReviewAdmin(admin.ModelAdmin):
    list_display = ["request", "author", "is_good", "text", "is_hidden"]
    list_editable = ["is_hidden"]
    list_filter = ["is_good", "is_hidden"]
    raw_id_fields = ["request", "author"]


@admin.register(StayRequest)
class StayRequestAdmin(admin.ModelAdmin):
    list_display = ["host", "name", "arrive", "nights", "status"]
    list_filter = ["status"]
    list_select_related = ["host__city"]
    raw_id_fields = ["host", "guest"]
