from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.db.models import Max, OuterRef, Q, Subquery
from django.http import Http404, HttpResponse, HttpResponseNotModified, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from booking.views import url_maker
from companions.models import CompanionPost
from hitch.models import HitchMatch
from hosting.models import StayRequest
from live.models import Responder

from . import service
from .forms import ComplaintForm, FirstMessageForm, MessageForm
from .models import Block, Conversation, Member, Message
from .notify import notify_message

SHOWN = 100  # последних сообщений на странице
Kind = Conversation.Kind


def _place(request, pk):
    person = get_object_or_404(Responder.objects.for_reader(request.user).select_related("user"), pk=pk)
    # На Памире место не раскрываем и здесь: иначе его увидел бы любой, кто нажал «Спросить».
    return person.user, None if person.is_vague else person.place, person.where(request.LANGUAGE_CODE), False


def _companion(request, pk):
    post = get_object_or_404(CompanionPost.objects.visible().select_related("author", "start_city"), pk=pk)
    return post.author, None, f"{post.start_date:%d.%m.%Y}, {post.start_city.get_name(request.LANGUAGE_CODE)}", False


def _stay(request, pk):
    """Гость и хозяин уже договорились: пишут друг другу сразу."""
    stay = get_object_or_404(StayRequest.objects.select_related("host__owner", "guest"), pk=pk)
    if request.user not in (stay.guest, stay.host.owner) or not stay.contacts_open:
        raise Http404
    return stay.host.owner if request.user == stay.guest else stay.guest, None, "", True


# Кому можно написать первым: (человек, место, о чём, согласие уже есть).
TARGETS = {Kind.PLACE: _place, Kind.COMPANION: _companion, Kind.STAY: _stay}


@login_required
@never_cache
def conversation_list(request):
    if cache.add("chat:cleanup", 1, 3600):
        service.clean_up()
    user = request.user
    mine = Member.objects.filter(conversation=OuterRef("pk"), user=user)
    rows = Conversation.objects.of(user).select_related("low", "high", "place").annotate(
        cleared=Subquery(mine.values("cleared")[:1]),
        newest=Max("messages__pk", filter=Q(messages__expires_at__gt=timezone.now())),
    )
    unread = set(Conversation.objects.unread_by(user).values_list("pk", flat=True))
    conversations = [row for row in rows if (row.newest or 0) > row.cleared]
    last = Message.objects.alive().in_bulk([row.newest for row in conversations])
    for row in conversations:
        row.name, row.last, row.is_unread = row.name_for(user), last.get(row.newest), row.pk in unread
        row.topic = row.place.get_name(request.LANGUAGE_CODE) if row.place else row.get_kind_display()
    # Заблокировать можно и того, кто не ответил: его имя и тогда не раскрываем.
    known = {row.other(user).pk for row in rows if row.is_open or row.starter_id != user.pk}
    blocked = [
        {"pk": item.pk, "name": item.whom.public_name if item.whom_id in known else _("Путешественник")}
        for item in Block.objects.filter(who=user).select_related("whom")
    ]
    return render(request, "chat/list.html", {
        "conversations": conversations, "blocked": blocked,
        "ride_offers": HitchMatch.objects.waiting_for(user).count(),
    })


@login_required
@never_cache
def ask(request, kind, pk):
    """Первое сообщение тому, кто сам разрешил себе написать."""
    if kind not in TARGETS:
        raise Http404
    other, place, title, is_agreed = TARGETS[kind](request, pk)
    if other == request.user:
        raise Http404
    known = Conversation.objects.filter(**Conversation.pair(request.user, other)).first()
    try:
        if is_agreed:
            if request.method != "POST":
                raise Http404
            service.check_can_meet(request.user, other)
            return redirect("chat:detail", service.connect(request.user, other, kind).pk)
        if known and (known.is_open or service.waits_for_answer(known, request.user)):
            return redirect("chat:detail", known.pk)
        form = FirstMessageForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            message = service.start(request.user, other, kind, form.cleaned_data["text"], place)
            request.user.remember_language()
            notify_message(message, url_maker(request))
            return redirect("chat:detail", message.conversation_id)
    except service.Refused as refusal:
        messages.warning(request, str(refusal))
        return redirect("chat:list")
    return render(request, "chat/ask.html", {
        "form": form, "title": title, "place": place, "name": "" if kind == Kind.PLACE else other.public_name,
    })


def _member(request, pk):
    return get_object_or_404(Member.objects.select_related("conversation__low", "conversation__high", "conversation__place"),
                             conversation=pk, user=request.user)


def _read(member, news):
    """Помечает прочитанным. Время пишем не чаще раза в минуту: открытый разговор опрашивает сервер постоянно."""
    now = timezone.now()
    last = max([member.last_read, *(message.pk for message in news)])
    if last > member.last_read or member.is_notified or not member.seen_at or (now - member.seen_at).total_seconds() > 60:
        Member.objects.filter(pk=member.pk).update(last_read=last, is_notified=False, seen_at=now)


def _news(request, member, after=0):
    """Сообщения после указанного номера и состояние разговора — одинаково для страницы, опроса и отправки."""
    found = Message.objects.seen_by(member).filter(pk__gt=after).defer("photo__data").select_related("photo", "author")
    # При открытии нужны последние сообщения, при опросе — следующие по порядку: иначе часть пропала бы.
    news = list(found.order_by("pk")[:SHOWN]) if after else list(found.order_by("-pk")[:SHOWN])[::-1]
    _read(member, news)
    conversation = member.conversation
    return news, {
        "waiting": service.waits_for_answer(conversation, request.user),
        "is_open": conversation.is_open or conversation.starter_id != request.user.pk,
        "blocked": service.is_blocked(conversation.low, conversation.high), "name": conversation.name_for(request.user),
    }


@login_required
@never_cache
def conversation(request, pk):
    member = _member(request, pk)
    if request.method == "POST":
        return _send(request, member)
    news, state = _news(request, member)
    talk = member.conversation
    return render(request, "chat/detail.html", {
        "conversation": talk, "chat_messages": news, "state": state,
        "topic": talk.place.get_name(request.LANGUAGE_CODE) if talk.place else talk.get_kind_display(),
        "last": news[-1].pk if news else 0, "complaint": ComplaintForm(),
        "js_strings": {
            "offline": _("Нет связи. Сообщение осталось в поле, отправьте его позже."), "photo_ready": _("Фото готово к отправке."),
            "photo_bad": _("Не удалось открыть это фото."), "searching": _("Ищем вас…"),
            "no_location": _("Телефон не дал местоположение."), "sending": _("Отправляем…"),
            "confirm_point": _("Отправить собеседнику точку, где вы сейчас? Она исчезнет через три часа."),
        },
    })


def _payload(request, member, after):
    news, state = _news(request, member, after)
    html = "".join(render_to_string("chat/_message.html", {"message": message}, request) for message in news)
    return state | {"html": html, "last": news[-1].pk if news else after}


def _after(value):
    return int(value) if value and value.isdecimal() and len(value) < 19 else 0


def _send(request, member):
    is_script = request.headers.get("X-Requested-With") == "fetch"
    form, error = MessageForm(request.POST, request.FILES), ""
    if form.is_valid():
        data = form.cleaned_data
        try:
            message = service.send(member.conversation, request.user, data["text"], data["photo"], data["point"], data["nonce"])
            notify_message(message, url_maker(request))
        except service.Refused as refusal:
            error = str(refusal)
    else:
        error = " ".join(text for errors in form.errors.values() for text in errors)
    if is_script:
        if error:
            return JsonResponse({"error": error}, status=400)
        return JsonResponse(_payload(request, _member(request, member.conversation_id), _after(request.POST.get("after"))))
    if error:
        messages.warning(request, error)
    return redirect("chat:detail", member.conversation_id)


@login_required
@never_cache
@require_GET
def feed(request, pk):
    return JsonResponse(_payload(request, _member(request, pk), _after(request.GET.get("after"))))


@login_required
@require_GET
def photo(request, pk):
    """Фото видят только двое. Браузер хранит копию, но каждый раз спрашивает разрешения."""
    message = get_object_or_404(Message.objects.alive().filter(photo__isnull=False), pk=pk)
    member = get_object_or_404(Member, conversation=message.conversation_id, user=request.user)
    if message.pk <= member.cleared:
        raise Http404
    tag = f'"photo-{pk}"'
    if request.headers.get("If-None-Match") == tag:
        response = HttpResponseNotModified()
    else:
        response = HttpResponse(bytes(message.photo.data), content_type="image/jpeg")
    response["ETag"], response["Cache-Control"] = tag, "private, no-cache"
    return response


@login_required
@require_POST
def clear(request, pk):
    """Удаляет переписку у себя. Когда её удалили оба, она исчезает совсем."""
    with transaction.atomic():
        talk = get_object_or_404(Conversation.objects.of(request.user).select_for_update(of=("self",)), pk=pk)
        last = talk.messages.aggregate(last=Max("pk"))["last"] or 0
        talk.members.filter(user=request.user).update(cleared=last, last_read=last)
        if not talk.members.filter(cleared__lt=last).exists():
            talk.messages.all().delete()
    messages.success(request, _("Переписка удалена у вас."))
    return redirect("chat:list")


@login_required
@require_POST
def block(request, pk):
    talk = _member(request, pk).conversation
    service.block(request.user, talk.other(request.user))
    messages.success(request, _("Этот человек больше не сможет вам писать."))
    return redirect("chat:list")


@login_required
@require_POST
def unblock(request, pk):
    get_object_or_404(Block, pk=pk, who=request.user).delete()
    messages.success(request, _("Человек снова может вам писать."))
    return redirect("chat:list")


@login_required
@require_POST
def report(request, pk):
    talk = _member(request, pk).conversation
    form = ComplaintForm(request.POST)
    if form.is_valid():
        service.complain(request.user, talk.other(request.user), form.cleaned_data["reason"], talk)
        messages.success(request, _("Спасибо. Модератор получит последние сообщения, а человек больше не сможет вам писать."))
    return redirect("chat:list")
