import secrets

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from kuhiston.limits import often, spend
from kuhiston.security import site_url
from places.models import Place
from trips.service import share_query
from users.models import User

from .forms import BallotForm
from .models import LIFE, MAX_BALLOTS, SKIP, WANT, Ballot, Board

BOARDS_PER_DAY = 10
COOKIE = "kuh-voter"


@login_required
@never_cache
def create(request):
    """Из планировщика приходит готовый план. Создаём по кнопке, а не по ссылке: GET ничего не меняет."""
    plan = share_query(QueryDict(request.POST.get("plan") or request.GET.get("plan", "")))
    if not plan:
        messages.info(request, _("Сначала соберите поездку, потом зовите друзей."))
        return redirect("trips:plan")
    if request.method != "POST":
        return render(request, "together/create.html", {"plan": plan})
    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)  # двойное нажатие не создаст два голосования
        board = Board.objects.filter(author=request.user, plan_query=plan).alive().first()
        if not board:
            if not spend(request.user, "board", BOARDS_PER_DAY):
                messages.warning(request, _("На сегодня достаточно. Продолжите завтра."))
                return redirect("together:mine")
            board = Board.objects.create(author=request.user, plan_query=plan, expires_at=timezone.now() + LIFE)
    return redirect("together:board", board.token)


@login_required
@never_cache
def mine(request):
    if cache.add("together:cleanup", 1, 3600):
        Board.objects.filter(expires_at__lt=timezone.now()).delete()
    boards = list(Board.objects.alive().filter(author=request.user).prefetch_related("ballots"))
    places = Place.objects.published().in_bulk({pk for board in boards for pk in board.place_ids})
    for board in boards:
        board.names = [places[pk].get_name(request.LANGUAGE_CODE) for pk in board.place_ids if pk in places]
    return render(request, "together/mine.html", {"boards": boards})


@login_required
@require_POST
def delete(request, token):
    get_object_or_404(Board, token=token, author=request.user).delete()
    messages.success(request, _("Удалено. Ссылка больше не работает."))
    return redirect("together:mine")


@never_cache
def board(request, token):
    board = get_object_or_404(Board.objects.alive().select_related("author"), token=token)
    found = Place.objects.published().select_related("category", "region").prefetch_related("photos").in_bulk(board.place_ids)
    places = [found[pk] for pk in board.place_ids if pk in found]
    voter = request.COOKIES.get(COOKIE, "")[:40]
    own = board.ballots.filter(voter=voter).first() if voter else None
    form = BallotForm(request.POST or None, places=places, initial=_initial(request, board, own))
    if request.method == "POST" and form.is_valid():
        voter = voter or secrets.token_urlsafe(16)
        if often(request, "ballot", 20):
            messages.warning(request, _("Слишком много запросов подряд. Подождите минуту."))
        elif _save(board, voter, form):
            messages.success(request, _("Спасибо! Ваш голос учтён. Его можно поменять."))
        else:
            messages.warning(request, _("Здесь уже проголосовали %s человек, больше нельзя.") % MAX_BALLOTS)
        response = redirect(f"{request.path}#result")
        response.set_cookie(
            COOKIE, voter, max_age=int(LIFE.total_seconds()), httponly=True, samesite="Lax", secure=request.is_secure(),
        )
        return _private(response)
    ballots = list(board.ballots.all())
    rows = []
    for place in places:
        marks = [(ballot.name, ballot.marks.get(str(place.pk), 0)) for ballot in ballots]
        rows.append({
            "place": place, "wants": [name for name, mark in marks if mark == WANT], "skips": [name for name, mark in marks if mark == SKIP],
        })
    return _private(render(request, "together/board.html", {
        "board": board, "form": form, "own": own, "is_author": request.user == board.author, "ballots": ballots,
        "rows": sorted(rows, key=lambda row: len(row["skips"]) - len(row["wants"])),
        "common_url": f"{reverse('trips:plan')}?{board.common_query(ballots)}" if ballots else "",
        "first_url": f"{reverse('trips:plan')}?{board.plan_query}", "link_url": site_url(request, request.path),
    }))


def _initial(request, board, own):
    if own:
        return {"name": own.name, "days": own.days, "pace": own.pace, **{f"place-{pk}": mark for pk, mark in own.marks.items()}}
    params = board.params
    days, pace = params.get("days", ""), params.get("pace", "normal")
    return {
        "name": request.user.public_name if request.user == board.author else "",
        "days": int(days) if days.isdecimal() else 3, "pace": pace if pace in dict(BallotForm.PACES) else "normal",
    }


def _save(board, voter, form):
    with transaction.atomic():
        # Автор мог удалить голосование, пока человек выбирал. Двадцать первый голос не проскочит.
        get_object_or_404(Board.objects.alive().select_for_update(of=("self",)), pk=board.pk)
        if board.ballots.exclude(voter=voter).count() >= MAX_BALLOTS:
            return False
        Ballot.objects.update_or_create(board=board, voter=voter, defaults={
            "name": form.cleaned_data["name"], "days": form.cleaned_data["days"], "pace": form.cleaned_data["pace"], "marks": form.marks(),
        })
    return True


def _private(response):
    response["Referrer-Policy"] = "same-origin"  # тайная ссылка не должна утечь на другие сайты
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
