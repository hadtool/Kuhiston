from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.db.models import Prefetch
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from kuhiston.limits import spend
from kuhiston.moderation import FORBIDDEN_WORDS, find_forbidden_words

from .forms import RideReportForm
from .models import RideLine, RideReport, fresh_since, summary

REPORTS_SHOWN = 3
REPORTS_PER_DAY = 10


def ride_list(request):
    fresh = RideReport.objects.filter(is_hidden=False, travelled_on__gte=fresh_since())
    lines = RideLine.objects.filter(country__is_active=True).select_related("country").prefetch_related(
        Prefetch("reports", queryset=fresh, to_attr="fresh_reports"),
    )
    form = None
    if request.method == "POST" and not request.user.is_authenticated:
        return redirect_to_login(request.path, "users:login")
    if request.user.is_authenticated:
        form = RideReportForm(
            request.POST or None, lines=lines, language=request.LANGUAGE_CODE, initial={"line": request.GET.get("line")},
        )
        if request.method == "POST" and form.is_valid():
            return _save(request, form.cleaned_data)
    return render(request, "rides/list.html", {"form": form, "lines": [{
        "id": line.pk, "name": line.get_name(request.LANGUAGE_CODE), "currency": line.country.get_currency(request.LANGUAGE_CODE),
        "summary": summary(line.fresh_reports), "reports": line.fresh_reports[:REPORTS_SHOWN],
    } for line in lines]})


def _save(request, data):
    if not spend(request.user, "ride-report", REPORTS_PER_DAY):
        messages.warning(request, _("На сегодня рассказов достаточно. Продолжите завтра."))
        return redirect("rides:list")
    key = {"line": data.pop("line"), "travelled_on": data.pop("travelled_on"), "author": request.user}
    text = f"{data['departure']} {data['comment']}"
    if any(find_forbidden_words(text, code) for code in FORBIDDEN_WORDS):
        data["is_hidden"] = True  # открыть скрытое может только модератор, поэтому False не пишем
    report, _created = RideReport.objects.update_or_create(**key, defaults=data)
    if report.is_hidden:
        messages.warning(request, _("Рассказ сохранён, но сначала его проверит модератор."))
    else:
        messages.success(request, _("Спасибо! Следующий пассажир не переплатит."))
    return redirect("rides:list")
