import hashlib
import logging

from django import forms
from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm, UserCreationForm
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import translation
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _lazy

from kuhiston import brand

from .models import User

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 10
BLOCK_SECONDS = 10 * 60
MAX_RESET_LETTERS = 3
RESET_SECONDS = 60 * 60


class TouristSignupForm(UserCreationForm):
    PURPOSES = [
        ("tourist", _lazy("Путешествую")),
        ("volunteer", _lazy("Хочу добавлять красивые места")),
        ("business", _lazy("У меня отель, ресторан, машина, или я гид")),
        ("agency", _lazy("Представляю турагентство")),
        ("host", _lazy("Готов принять гостей у себя бесплатно")),
    ]
    purpose = forms.ChoiceField(
        label=_lazy("Зачем вам аккаунт"), choices=PURPOSES, initial="tourist", required=False, widget=forms.RadioSelect,
        help_text=_lazy("Это только первый шаг: потом всё можно совмещать."),
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].label = _("Email (необязательно)")
        self.fields["email"].help_text = _("Для ответов на заявки и восстановления пароля.")
        self.order_fields(["purpose", "username", "email"])


class DeleteAccountForm(forms.Form):
    """Открытой сессии мало: удаление необратимо."""

    password = forms.CharField(
        label=_lazy("Текущий пароль"), strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_password(self):
        if not self.user.check_password(self.cleaned_data["password"]):
            raise forms.ValidationError(_("Неверный пароль."))
        return self.cleaned_data["password"]


class EmailForm(forms.ModelForm):
    """По почте восстанавливают пароль, поэтому открытой сессии для её смены мало."""

    password = forms.CharField(
        label=_lazy("Текущий пароль"), strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    class Meta:
        model = User
        fields = ("email",)

    def clean_password(self):
        if not self.instance.check_password(self.cleaned_data["password"]):
            raise forms.ValidationError(_("Неверный пароль."))
        return self.cleaned_data["password"]


class LimitedPasswordResetForm(PasswordResetForm):
    """Не больше нескольких писем в час на один адрес: иначе формой можно завалить чужую почту."""

    def save(self, **options):
        email = self.cleaned_data["email"].casefold()
        key = "reset:" + hashlib.sha256(email.encode()).hexdigest()
        cache.add(key, 0, RESET_SECONDS)
        if cache.incr(key) > MAX_RESET_LETTERS:
            return  # ответ на странице тот же: он не должен выдавать, есть ли такой адрес
        users = list(self.get_users(self.cleaned_data["email"]))
        if users:
            with translation.override(users[0].language):
                self._send_letter(users, options["request"])

    def _send_letter(self, users, request):
        """Одно письмо на адрес, даже если аккаунтов несколько: иначе лимит считал бы запросы, а не письма."""
        site = f"{request.scheme}://{settings.SITE_DOMAIN or request.get_host()}"
        lines = [_("Вы или кто-то другой попросили сменить пароль. Откройте ссылку и придумайте новый:"), ""]
        for user in users:
            path = reverse("users:password_reset_confirm", args=[
                urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user),
            ])
            lines += [f"{user.get_username()}: {site}{path}", ""]
        lines.append(_("Если это были не вы, просто удалите письмо: пароль останется прежним."))
        try:
            send_mail(_("%s: новый пароль") % brand.APP_NAME, "\n".join(lines), None, [users[0].email])
        except Exception:  # сеть или провайдер почты: страница не должна падать
            logger.exception("Не удалось отправить письмо о смене пароля")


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
