import hashlib

from django import forms
from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.cache import cache
from django.utils.translation import gettext as _

from .models import User

MAX_ATTEMPTS = 10
BLOCK_SECONDS = 10 * 60


class TouristSignupForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username",)


class AttemptLimitMixin:
    """Останавливает подбор пароля. Счётчик на пару «адрес + логин»: чужой перебор
    не блокирует вход самому владельцу аккаунта."""

    def _attempts_key(self):
        address = self.request.META.get("REMOTE_ADDR", "")
        if not settings.DEBUG:  # за прокси Render настоящий адрес — последний в списке
            address = self.request.META.get("HTTP_X_FORWARDED_FOR", address).split(",")[-1].strip()
        name = (self.data.get("username") or "").casefold()
        return "login:" + hashlib.sha256(f"{address}|{name}".encode()).hexdigest()

    def clean(self):
        key = self._attempts_key()
        if cache.get(key, 0) >= MAX_ATTEMPTS:
            raise forms.ValidationError(_("Слишком много попыток входа. Подождите 10 минут."))
        try:
            cleaned = super().clean()
        except forms.ValidationError:
            cache.set(key, cache.get(key, 0) + 1, BLOCK_SECONDS)
            raise
        cache.delete(key)
        return cleaned


class LimitedAuthenticationForm(AttemptLimitMixin, AuthenticationForm):
    pass


class LimitedAdminAuthenticationForm(AttemptLimitMixin, AdminAuthenticationForm):
    pass
