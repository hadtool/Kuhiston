import time

import segno
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordResetConfirmView, PasswordResetView
from django.db.models import F
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from kuhiston.limits import forget, hit, often
from push.service import keep_only_this_device

from . import second_factor
from .forms import (
    BLOCK_SECONDS,
    MAX_ATTEMPTS,
    CodeForm,
    DeleteAccountForm,
    EmailForm,
    LimitedAuthenticationForm,
    LimitedPasswordResetForm,
    NewPasswordForm,
    OwnPasswordForm,
    SecondFactorForm,
    TouristSignupForm,
)
from .models import SecondFactor, User
from .notify import warn_owner

CODE_SECONDS = 5 * 60
SIGNUPS_PER_HOUR = 20  # в кафе и у мобильных операторов один адрес на многих


def _next_url(request):
    """Куда вернуть после входа. Чужие адреса отбрасываем (open redirect)."""
    url = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return url
    return ""


# Куда вести после регистрации: сразу к делу, ради которого человек пришёл.
FIRST_STEPS = {
    "volunteer": "places:volunteer_place_add",
    "business": "booking:object_add",
    "agency": "tours:agency_edit",
    "host": "hosting:edit",
}


def signup(request):
    next_url = _next_url(request)
    form = TouristSignupForm(request.POST or None, initial={"purpose": request.GET.get("as", "tourist")})
    if request.method == "POST" and form.is_valid():
        if often(request, "signup", SIGNUPS_PER_HOUR, 3600):
            messages.warning(request, _("С вашего адреса создали слишком много аккаунтов. Попробуйте через час."))
            return render(request, "registration/signup.html", {"form": form, "next": next_url}, status=429)
        user = form.save()
        user.remember_language()
        login(request, user)
        purpose = form.cleaned_data["purpose"]
        if purpose == "volunteer":
            user.allow("volunteer")
        return redirect(FIRST_STEPS.get(purpose) or next_url or "home")
    return render(request, "registration/signup.html", {"form": form, "next": next_url})


def login_view(request):
    next_url = _next_url(request)
    form = LimitedAuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        if SecondFactor.objects.filter(user=user).exists():
            _wait_for_code(request, user)
            return redirect(f"{reverse('users:code')}?{urlencode({'next': next_url})}")
        user.remember_language()
        login(request, user)
        return redirect(next_url or "home")
    return render(request, "registration/login.html", {
        "form": form, "next": next_url, "email_ready": settings.EMAIL_READY,
    })


def _wait_for_code(request, user):
    """Пароль верный, но человек ещё не вошёл: ждём код."""
    request.session["pending_login"] = {
        "user": user.pk, "until": time.time() + CODE_SECONDS, "hash": user.get_session_auth_hash(),
    }


def _waiting_user(request):
    pending = request.session.get("pending_login") or {}
    if pending.get("until", 0) < time.time():
        return None
    user = User.objects.filter(pk=pending["user"], is_active=True, second_factor__isnull=False).first()
    # Пароль сменили, пока ждали код: начинаем сначала.
    return user if user and constant_time_compare(user.get_session_auth_hash(), pending["hash"]) else None


def _accept_code(request, form, user):
    """Проверяет код. Счётчик на человека: у кого есть пароль, не должен перебрать миллион кодов."""
    name = f"code:{user.pk}"
    if not hit(name, MAX_ATTEMPTS, BLOCK_SECONDS):  # считаем до проверки: одновременные попытки лимит не обойдут
        form.add_error("code", _("Слишком много попыток. Подождите 10 минут."))
        return False
    used = second_factor.check(user, form.cleaned_data["code"])
    if not used:
        form.add_error("code", _("Код не подошёл. Дождитесь следующего или проверьте часы телефона."))
        return False
    forget(name)
    if used == "backup":
        warn_owner(user, "backup")
    return True


@never_cache
def code(request):
    """Второй шаг входа."""
    user = _waiting_user(request)
    if not user:
        return redirect("users:login")
    form = CodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid() and _accept_code(request, form, user):
        request.session.pop("pending_login", None)
        user.remember_language()
        login(request, user)
        request.session["second_factor"] = True
        return redirect(_next_url(request) or "home")
    return render(request, "registration/code.html", {"form": form, "next": _next_url(request)})


@login_required
@never_cache
def security(request):
    return render(request, "registration/security.html", {"factor": SecondFactor.objects.filter(user=request.user).first()})


@login_required
@never_cache
def second_factor_page(request):
    """Включить вход с кодом. Если он уже включён, а код не вводили — попросить его."""
    user, next_url = request.user, _next_url(request)
    if SecondFactor.objects.filter(user=user).exists():
        if request.session.get("second_factor"):
            return redirect(next_url or "users:security")
        form = CodeForm(request.POST or None)
        if request.method == "POST" and form.is_valid() and _accept_code(request, form, user):
            request.session["second_factor"] = True
            return redirect(next_url or "users:security")
        return render(request, "registration/code.html", {"form": form, "next": next_url})

    form = SecondFactorForm(request.POST or None, user=user)
    salt = request.session.get("new_factor")
    if not salt:
        salt = request.session["new_factor"] = second_factor.new_salt()
    if request.method == "POST" and form.is_valid():
        step = second_factor.matching_step(salt, form.cleaned_data["code"].replace(" ", ""))
        if step:
            codes = second_factor.enable(user, salt, step)
            del request.session["new_factor"]
            if codes is None:
                messages.info(request, _("Вход с кодом уже включён на другом устройстве. Введите код оттуда."))
                return redirect("users:second_factor")
            _close_other_sessions(request)
            request.session["second_factor"] = True
            warn_owner(user, "factor_on")
            return render(request, "registration/backup_codes.html", {"codes": codes, "next": next_url})
        form.add_error("code", _("Код не подошёл. Дождитесь следующего или проверьте часы телефона."))
    qr = segno.make(second_factor.link_for(salt, user.get_username()), error="m", micro=False)
    return render(request, "registration/second_factor.html", {
        "form": form, "next": next_url, "qr": mark_safe(qr.svg_inline(scale=5, border=2, omitsize=True)),
        "secret": second_factor.as_text(salt), "is_required": user.is_staff and settings.ADMIN_SECOND_FACTOR,
    })


@login_required
def second_factor_off(request):
    form = OwnPasswordForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        second_factor.disable([request.user.pk])
        request.session.pop("second_factor", None)
        _close_other_sessions(request)
        warn_owner(request.user, "factor_off")
        messages.success(request, _("Вход с кодом выключен."))
        return redirect("users:security")
    return render(request, "registration/second_factor_off.html", {"form": form})


def _close_other_sessions(request):
    """Все остальные устройства выйдут при следующем запросе, это останется."""
    old_key = request.session.session_key
    User.objects.filter(pk=request.user.pk).update(session_epoch=F("session_epoch") + 1)
    request.user.refresh_from_db(fields=["session_epoch"])
    update_session_auth_hash(request, request.user)
    keep_only_this_device(request, old_key)


@login_required
@require_POST
def logout_others(request):
    _close_other_sessions(request)
    messages.success(request, _("Готово. На остальных устройствах нужно войти заново."))
    return redirect("users:security")


@login_required
def password(request):
    form = NewPasswordForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        old_key = request.session.session_key
        update_session_auth_hash(request, form.save())
        keep_only_this_device(request, old_key)
        warn_owner(request.user, "password")
        messages.success(request, _("Пароль изменён. На остальных устройствах нужно войти заново."))
        return redirect("users:security")
    return render(request, "registration/password.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("home")


@login_required
def email(request):
    """Почта для ответов на заявки и восстановления пароля."""
    old = request.user.email
    form = EmailForm(request.POST or None, instance=request.user, user=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        if old and old != request.user.email:
            warn_owner(request.user, "email", address=old)
        messages.success(request, _("Почта сохранена."))
        return redirect(_next_url(request) or "booking:my_requests")
    return render(request, "registration/email.html", {"form": form, "next": _next_url(request)})


@login_required
def delete(request):
    """Удаление аккаунта самим человеком. Сотрудников удаляют в админке."""
    from booking.account import delete_account  # booking сам зависит от users
    from booking.views import url_maker
    from hitch.service import is_driving

    if request.user.is_staff:
        raise Http404
    if is_driving(request.user):
        messages.warning(request, _("Вы везёте пассажира. Удалить аккаунт можно, когда он доедет, или через сутки."))
        return redirect("hitch:mine")
    form = DeleteAccountForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        user, make_url = request.user, url_maker(request)
        logout(request)
        delete_account(user, make_url)
        messages.success(request, _("Аккаунт удалён."))
        return redirect("home")
    return render(request, "registration/delete.html", {"form": form})


class PasswordReset(PasswordResetView):
    template_name = "registration/reset.html"
    form_class = LimitedPasswordResetForm
    success_url = reverse_lazy("users:login")

    def dispatch(self, request, *args, **kwargs):
        if not settings.EMAIL_READY:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        messages.success(self.request, _("Если такой адрес есть, мы отправили на него ссылку. Проверьте и папку «Спам»."))
        return super().form_valid(form)


class PasswordResetConfirm(PasswordResetConfirmView):
    template_name = "registration/reset_confirm.html"
    success_url = reverse_lazy("users:login")

    def form_valid(self, form):
        messages.success(self.request, _("Пароль изменён. Войдите с новым паролем."))
        response = super().form_valid(form)
        warn_owner(self.user, "password")
        return response
