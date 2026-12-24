from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = list(UserAdmin.list_display) + ["role", "volunteer", "business"]
    list_filter = list(UserAdmin.list_filter) + ["role", "volunteer", "business"]
    fieldsets = UserAdmin.fieldsets + (("Права на сайте", {"fields": ("role", "volunteer", "business")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Права на сайте", {"fields": ("role", "volunteer", "business")}),)
