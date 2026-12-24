from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import LimitedAuthenticationForm, TouristSignupForm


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
        user = form.save()
        user.remember_language()
        login(request, user)
        return redirect(next_url or "home")
    return render(request, "registration/signup.html", {"form": form, "next": next_url})


def login_view(request):
    next_url = _next_url(request)
    form = LimitedAuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.get_user().remember_language()
        login(request, form.get_user())
        return redirect(next_url or "home")
    return render(request, "registration/login.html", {"form": form, "next": next_url})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("home")
