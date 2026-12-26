import logging

from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, PasswordResetForm, UserCreationForm
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import translation
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _lazy

from kuhiston import brand
from kuhiston.limits import forget, hit, is_over
from kuhiston.security import site_url

from .models import User

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 10
MAX_ADDRESS_ATTEMPTS = 60  # за одним мобильным адресом бывают сотни людей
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


class OwnPasswordForm(forms.Form):
    """Открытой сессии мало для необратимого: просим пароль. Попытки считаем, чтобы его не подобрали."""

    password = forms.CharField(
        label=_lazy("Текущий пароль"), strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_password(self):
        return check_own_password(self.user, self.cleaned_data["password"])


def check_own_password(user, password):
    name = f"own-password:{user.pk}"
    if is_over(name, MAX_ATTEMPTS):
        raise forms.ValidationError(_("Слишком много попыток. Подождите 10 минут."))
    if not user.check_password(password):
        hit(name, MAX_ATTEMPTS, BLOCK_SECONDS)
        raise forms.ValidationError(_("Неверный пароль."))
    forget(name)
    return password


class DeleteAccountForm(OwnPasswordForm):
    pass


class EmailForm(OwnPasswordForm, forms.ModelForm):
    """По почте восстанавливают пароль, поэтому открытой сессии для её смены мало."""

    class Meta:
        model = User
        fields = ("email",)

    field_order = ["email", "password"]


class NewPasswordForm(PasswordChangeForm):
    def clean_old_password(self):
        return check_own_password(self.user, self.cleaned_data["old_password"])


class CodeForm(forms.Form):
    """Код из приложения или запасной код."""

    code = forms.CharField(label=_lazy("Код"), max_length=20, widget=forms.TextInput(attrs={
        "autocomplete": "one-time-code", "autocapitalize": "none", "spellcheck": "false", "autofocus": True,
    }))


class SecondFactorForm(OwnPasswordForm, CodeForm):
    field_order = ["code", "password"]


class LimitedPasswordResetForm(PasswordResetForm):
    """Не больше нескольких писем в час на один адрес: иначе формой можно завалить чужую почту."""

    def save(self, **options):
        if not hit("reset:" + self.cleaned_data["email"].casefold(), MAX_RESET_LETTERS, RESET_SECONDS):
            return  # ответ на странице тот же: он не должен выдавать, есть ли такой адрес
        users = list(self.get_users(self.cleaned_data["email"]))
        if users:
            with translation.override(users[0].language):
                self._send_letter(users, options["request"])

    def _send_letter(self, users, request):
        """Одно письмо на адрес, даже если аккаунтов несколько: иначе лимит считал бы запросы, а не письма."""
        lines = [_("Вы или кто-то другой попросили сменить пароль. Откройте ссылку и придумайте новый:"), ""]
        for user in users:
            path = reverse("users:password_reset_confirm", args=[
                urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user),
            ])
            lines += [f"{user.get_username()}: {site_url(request, path)}", ""]
        lines.append(_("Если это были не вы, просто удалите письмо: пароль останется прежним."))
        try:
            send_mail(_("%s: новый пароль") % brand.APP_NAME, "\n".join(lines), None, [users[0].email])
        except Exception:  # сеть или провайдер почты: страница не должна падать
            logger.exception("Не удалось отправить письмо о смене пароля")


class LimitedAuthenticationForm(AuthenticationForm):
    """Останавливает подбор пароля. Счётчик на пару «адрес + логин»: чужой перебор не блокирует вход
    самому владельцу. Второй счётчик, на адрес, мешает пробовать один пароль на всех логинах подряд."""

    def clean(self):
        address = self.request.META.get("REMOTE_ADDR", "")
        pair = f"login:{address}|{(self.data.get('username') or '').casefold()}"
        if is_over(pair, MAX_ATTEMPTS) or is_over(f"login:{address}", MAX_ADDRESS_ATTEMPTS):
            raise forms.ValidationError(_("Слишком много попыток входа. Подождите 10 минут."))
        try:
            cleaned = super().clean()
        except forms.ValidationError:
            hit(pair, MAX_ATTEMPTS, BLOCK_SECONDS)
            hit(f"login:{address}", MAX_ADDRESS_ATTEMPTS, BLOCK_SECONDS)
            raise
        forget(pair)
        return cleaned
