import base64

from django.contrib import admin
from django.utils.html import format_html

from .models import Complaint

# Самих разговоров в админке нет намеренно: модератор видит только то, что приложили к жалобе.


@admin.register(Complaint)
class ComplaintAdmin(admin.ModelAdmin):
    list_display = ["created_at", "about_name", "about_total", "reason", "author", "is_done"]
    list_editable = ["is_done"]
    list_filter = ["is_done"]
    list_select_related = ["author", "about"]
    search_fields = ["about_name"]
    fields = ["created_at", "about", "about_name", "author", "reason", "evidence", "picture", "is_done"]
    readonly_fields = fields[:-1]

    def get_queryset(self, request):
        return super().get_queryset(request).defer("photo")

    def has_add_permission(self, request):
        return False

    @admin.display(description="всего жалоб на человека")
    def about_total(self, complaint):
        return complaint.about.complaints_received.count() if complaint.about else "—"

    @admin.display(description="последнее фото")
    def picture(self, complaint):
        if not complaint.photo:
            return "—"
        return format_html('<img alt="" style="max-width:480px" src="data:image/jpeg;base64,{}">', base64.b64encode(complaint.photo).decode())
