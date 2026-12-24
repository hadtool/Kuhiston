from django.contrib import admin
from django.db.models import Count

from .models import CompanionPost


@admin.register(CompanionPost)
class CompanionPostAdmin(admin.ModelAdmin):
    list_display = ["start_date", "start_city", "author", "note", "reports", "is_hidden"]
    list_editable = ["is_hidden"]
    list_filter = ["is_hidden"]
    list_select_related = ["start_city__country", "author"]
    raw_id_fields = ["author", "reported_by"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(reports_count=Count("reported_by"))

    @admin.display(description="жалоб", ordering="reports_count")
    def reports(self, post):
        return post.reports_count
