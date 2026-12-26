from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from . import second_factor
from .models import SecondFactor, User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = list(UserAdmin.list_display) + ["role", "volunteer", "business"]
    list_filter = list(UserAdmin.list_filter) + ["role", "volunteer", "business"]
    fieldsets = UserAdmin.fieldsets + (("Права на сайте", {"fields": ("role", "volunteer", "business")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Права на сайте", {"fields": ("role", "volunteer", "business")}),)


@admin.register(SecondFactor)
class SecondFactorAdmin(admin.ModelAdmin):
    """Человек потерял телефон и запасные коды: удалите запись, и он войдёт по паролю."""

    list_display = ["user", "created_at"]
    search_fields = ["user__username"]
    fields = readonly_fields = ["user", "created_at"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def delete_model(self, request, obj):
        second_factor.disable([obj.user_id])

    def delete_queryset(self, request, queryset):
        second_factor.disable(list(queryset.values_list("user_id", flat=True)))
