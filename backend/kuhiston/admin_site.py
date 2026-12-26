"""Админка: общий вход с сайтом и обязательный второй фактор."""

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode

from . import brand


class KuhistonAdminSite(admin.AdminSite):
    site_header = site_title = brand.APP_NAME

    def has_permission(self, request):
        if not super().has_permission(request):
            return False
        return request.session.get("second_factor", False) or not settings.ADMIN_SECOND_FACTOR

    def login(self, request, extra_context=None):
        """Своей формы пароля у админки нет: одна дверь — одни и те же ограничения."""
        target = reverse("admin:index")
        wanted = request.GET.get("next", "")
        if wanted.startswith(target):
            target = wanted
        if self.has_permission(request):
            return redirect(target)
        if request.user.is_active and request.user.is_staff:
            return redirect(f"{reverse('users:second_factor')}?{urlencode({'next': target})}")
        return redirect_to_login(target, "users:login")
