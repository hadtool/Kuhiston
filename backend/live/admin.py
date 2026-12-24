from django.contrib import admin

from .models import Checkin


@admin.register(Checkin)
class CheckinAdmin(admin.ModelAdmin):
    """Без имён и точек: сотрудникам тоже незачем знать, где находится человек."""

    list_display = ["place", "is_public", "created_at"]
    list_filter = ["is_public"]
    list_select_related = ["place"]
    fields = readonly_fields = ["place", "is_public", "created_at"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
