from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordResetConfirmView, PasswordResetView
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .forms import DeleteAccountForm, EmailForm, LimitedAuthenticationForm, LimitedPasswordResetForm, TouristSignupForm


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
        form.get_user().remember_language()
        login(request, form.get_user())
        return redirect(next_url or "home")
    return render(request, "registration/login.html", {
        "form": form, "next": next_url, "email_ready": settings.EMAIL_READY,
    })


@require_POST
def logout_view(request):
    logout(request)
    return redirect("home")


@login_required
def email(request):
    """Почта для ответов на заявки и восстановления пароля."""
    form = EmailForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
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
        return super().form_valid(form)
