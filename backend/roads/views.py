from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.db.models import Prefetch
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from kuhiston.moderation import FORBIDDEN_WORDS, find_forbidden_words

from .forms import RoadReportForm
from .models import RoadReport, RoadSegment

REPORTS_SHOWN = 3


def road_list(request):
    """Состояние дорог по отчётам путешественников и форма отчёта."""
    visible = RoadReport.objects.filter(is_hidden=False).select_related("author")
    segments = RoadSegment.objects.filter(country__is_active=True).prefetch_related(
        Prefetch("reports", queryset=visible, to_attr="visible_reports"),
    )
    form = None
    if request.method == "POST" and not request.user.is_authenticated:
        return redirect_to_login(request.path, "users:login")
    if request.user.is_authenticated:
        form = RoadReportForm(
            request.POST or None, segments=segments, language=request.LANGUAGE_CODE,
            initial={"segment": request.GET.get("road")},
        )
        if request.method == "POST" and form.is_valid():
            data = form.cleaned_data
            rude = any(find_forbidden_words(data["comment"], code) for code in FORBIDDEN_WORDS)
            same_day = {"segment": data["segment"], "author": request.user, "travelled_on": data["travelled_on"]}
            # Решение модератора новая правка не отменяет.
            hidden = rude or RoadReport.objects.filter(**same_day, is_hidden=True).exists()
            RoadReport.objects.update_or_create(
                **same_day, defaults={"status": data["status"], "comment": data["comment"], "is_hidden": hidden},
            )
            if hidden:
                messages.warning(request, _("Отчёт сохранён, но сначала его проверит модератор."))
            else:
                messages.success(request, _("Спасибо! Ваш отчёт поможет тем, кто едет следом."))
            return redirect("roads:list")
    roads = []
    for segment in segments:
        latest = segment.visible_reports[0] if segment.visible_reports else None
        roads.append({
            "id": segment.pk,
            "name": segment.get_name(request.LANGUAGE_CODE),
            "latest": latest if latest and latest.is_fresh else None,
            "reports": segment.visible_reports[:REPORTS_SHOWN],
        })
    return render(request, "roads/list.html", {"roads": roads, "form": form})
