from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from kuhiston.moderation import FORBIDDEN_WORDS, find_forbidden_words
from places.models import City, Place
from trips.service import share_query
from users.models import User

from .forms import CompanionPostForm
from .models import MAX_ACTIVE, REPORTS_TO_HIDE, CompanionPost

POSTS_SHOWN = 60
POSTS_PER_DAY = 6
CONTACTS_PER_DAY = 20


def _spend(user, action, limit):
    """Не больше limit действий в сутки. Счётчик в кэше: точность до перезапуска здесь достаточна."""
    key = f"companions:{action}:{user.pk}:{timezone.localdate()}"
    cache.add(key, 0, 86400)
    return cache.incr(key) <= limit


def _public_plan(plan, post):
    """План для доски: старт — выбранный город, а не точные координаты дома или гостиницы."""
    if not plan:
        return ""
    query = QueryDict(plan, mutable=True)
    query["start"], query["days"], query["month"] = post.start_city.code, str(post.days), str(post.start_date.month)
    return share_query(query)


def post_list(request):
    if cache.add("companions:cleanup", 1, 3600):
        CompanionPost.objects.outdated().delete()  # контакты не должны лежать у нас вечно
    everyone = CompanionPost.objects.select_related("author", "start_city")
    # Свои — отдельно: автор должен видеть и удалить даже скрытое объявление.
    own = list(everyone.active().filter(author=request.user)) if request.user.is_authenticated else []
    others = everyone.visible().exclude(pk__in=[post.pk for post in own])
    posts = own + list(others[:POSTS_SHOWN])
    places = Place.objects.published().in_bulk({pk for post in posts for pk in post.place_ids})
    for post in posts:
        post.places = [places[pk].get_name(request.LANGUAGE_CODE) for pk in post.place_ids if pk in places]
        post.city_name = post.start_city.get_name(request.LANGUAGE_CODE)
    return render(request, "companions/list.html", {"posts": posts})


@login_required
def post_add(request):
    plan = share_query(QueryDict(request.GET.get("plan", "")))
    asked = QueryDict(plan)
    form = CompanionPostForm(request.POST or None, language=request.LANGUAGE_CODE, initial={
        "start_city": City.objects.filter(code=asked.get("start", "")).first(), "days": asked.get("days"), "seats": 2,
    })
    if request.method == "POST" and form.is_valid():
        if not _spend(request.user, "add", POSTS_PER_DAY):
            messages.warning(request, _("Сегодня вы разместили слишком много объявлений. Попробуйте завтра."))
            return redirect("companions:list")
        with transaction.atomic():
            # Блокируем автора: иначе два быстрых нажатия обошли бы ограничение.
            User.objects.select_for_update().get(pk=request.user.pk)
            if request.user.companion_posts.active().count() >= MAX_ACTIVE:
                messages.warning(request, _("У вас уже три объявления. Удалите одно, чтобы добавить новое."))
                return redirect("companions:list")
            post = form.save(commit=False)
            post.author, post.plan_query = request.user, _public_plan(plan, post)
            post.is_hidden = any(find_forbidden_words(post.note, code) for code in FORBIDDEN_WORDS)
            post.save()
        if post.is_hidden:
            messages.warning(request, _("Объявление сохранено, но сначала его проверит модератор."))
        else:
            messages.success(request, _("Объявление на доске. Когда найдёте компанию, удалите его."))
        return redirect("companions:list")
    return render(request, "companions/form.html", {"form": form, "plan": plan})


@login_required
@require_POST
@never_cache
def post_contact(request, pk):
    """Контакт — по отдельному запросу: так его труднее собрать со всей доски разом."""
    post = get_object_or_404(CompanionPost.objects.visible().select_related("author"), pk=pk)
    if not _spend(request.user, "contact", CONTACTS_PER_DAY):
        messages.warning(request, _("Сегодня вы открыли слишком много контактов. Попробуйте завтра."))
        return redirect("companions:list")
    return render(request, "companions/contact.html", {"post": post})


@login_required
@require_POST
def post_close(request, pk):
    """Автор нашёл компанию или передумал. Удаляем совсем: контакт больше не нужен."""
    get_object_or_404(CompanionPost, pk=pk, author=request.user).delete()
    messages.success(request, _("Объявление удалено."))
    return redirect("companions:list")


@login_required
@require_POST
def post_report(request, pk):
    with transaction.atomic():
        # Блокируем объявление: две жалобы сразу могли бы проскочить мимо третьей.
        locked = CompanionPost.objects.visible().exclude(author=request.user).select_for_update(of=("self",))
        post = get_object_or_404(locked, pk=pk)
        already = post.reported_by.filter(pk=request.user.pk).exists()
        post.reported_by.add(request.user)
        # Ровно на третьей жалобе: если модератор вернул объявление, следующая его уже не скроет.
        if not already and post.reported_by.count() == REPORTS_TO_HIDE:
            CompanionPost.objects.filter(pk=pk).update(is_hidden=True)
    messages.success(request, _("Спасибо, модератор проверит объявление."))
    return redirect("companions:list")
