import hashlib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.core.cache import cache
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .forms import TouristSignupForm

MAX_ATTEMPTS = 10
BLOCK_SECONDS = 10 * 60


def _next_url(request):
    """Куда вернуть после входа. Чужие адреса отбрасываем (open redirect)."""
    url = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return url
    return ""


def signup(request):
    next_url = _next_url(request)
    form = TouristSignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        return redirect(next_url or "home")
    return render(request, "registration/signup.html", {"form": form, "next": next_url})


def _attempts_key(request):
    """Счётчик на пару «адрес + логин»: чужой перебор не блокирует вход самому владельцу."""
    address = request.META.get("REMOTE_ADDR", "")
    if not settings.DEBUG:  # за прокси Render настоящий адрес — последний в списке
        address = request.META.get("HTTP_X_FORWARDED_FOR", address).split(",")[-1].strip()
    name = request.POST.get("username", "").casefold()
    return "login:" + hashlib.sha256(f"{address}|{name}".encode()).hexdigest()


def login_view(request):
    next_url = _next_url(request)
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST":
        key = _attempts_key(request)
        if cache.get(key, 0) >= MAX_ATTEMPTS:
            messages.error(request, _("Слишком много попыток входа. Подождите 10 минут."))
            return render(request, "registration/login.html", {
                "form": AuthenticationForm(request), "next": next_url,
            }, status=429)
        if form.is_valid():
            cache.delete(key)
            login(request, form.get_user())
            return redirect(next_url or "home")
        cache.set(key, cache.get(key, 0) + 1, BLOCK_SECONDS)
    return render(request, "registration/login.html", {"form": form, "next": next_url})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("home")
