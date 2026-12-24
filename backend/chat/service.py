"""Правила переписки: кто кому и сколько может писать."""

import re
from datetime import timedelta
from io import BytesIO

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.translation import gettext as _
from PIL import Image

from kuhiston.moderation import FORBIDDEN_WORDS, find_forbidden_words
from places.images import shrink_image
from users.models import User

from .models import KEEP_COMPLAINT, KEEP_PHOTO, KEEP_POINT, KEEP_TEXT, Block, Complaint, Conversation, Member, Message, Photo

DAY = timedelta(days=1)
STARTS_PER_DAY = 10
STARTS_FOR_NEWCOMER = 3  # аккаунту меньше суток
MESSAGES_PER_DAY = 300
PHOTOS_PER_DAY = 20
PHOTO_SIDE, PHOTO_QUALITY = 1280, 70
PHOTO_BUDGET = 60 * 1024 * 1024  # все фото вместе: бесплатная база небольшая
COMPLAINTS_TO_MUTE = 3
EVIDENCE = 12  # сообщений в отрывке для модератора

CONTACT = re.compile(r"https?:|www\.|t\.me|wa\.me|@\w{4,}|\w@\w|(?:\d[\s().-]*){7,}", re.IGNORECASE)


class Refused(Exception):
    """Отправить нельзя. Текст показываем человеку."""


def check_public_text(text):
    """Для первого сообщения и подписей, которые видят незнакомые люди."""
    if CONTACT.search(text):
        raise ValidationError(_("Без ссылок, телефонов и адресов: ими обменяетесь, когда вам ответят."))
    if any(find_forbidden_words(text, language) for language in FORBIDDEN_WORDS):
        raise ValidationError(_("В тексте есть слова, которые мы не публикуем. Напишите иначе."))
    return text


def is_blocked(one, two):
    return Block.objects.between(one, two).exists()


def is_muted(user):
    """На человека пожаловались несколько разных людей: до решения модератора новых разговоров он не начинает."""
    open_complaints = Complaint.objects.filter(about=user, is_done=False)
    return open_complaints.values("author").distinct().count() >= COMPLAINTS_TO_MUTE


def check_can_meet(user, other):
    """Общее условие для первого шага к незнакомому человеку: вопрос, поездка."""
    if user.pk == other.pk:
        raise Refused(_("Это вы сами."))
    if not other.is_active or is_blocked(user, other):
        raise Refused(_("Этому человеку сейчас нельзя написать."))
    if is_muted(user):
        raise Refused(_("На вас поступило несколько жалоб. Модератор их разберёт, и вы снова сможете писать новым людям."))


def lock_people(*people):
    """Блокировка людей всегда в одном порядке: иначе два встречных запроса ждали бы друг друга вечно."""
    list(User.objects.select_for_update(no_key=True).filter(pk__in=[person.pk for person in people]).order_by("pk"))


def _conversation(user, other, kind, place, is_open):
    """Разговор пары под блокировкой. Вызывать внутри транзакции."""
    conversation, is_new = Conversation.objects.get_or_create(
        **Conversation.pair(user, other), defaults={"kind": kind, "place": place, "starter": user, "is_open": is_open},
    )
    if is_new:
        Member.objects.bulk_create([Member(conversation=conversation, user=person) for person in (user, other)])
        return conversation
    conversation = Conversation.objects.select_for_update().get(pk=conversation.pk)
    conversation.kind, conversation.place = kind, place
    conversation.is_open = conversation.is_open or is_open
    conversation.save(update_fields=["kind", "place", "is_open"])
    return conversation


def start(user, other, kind, text, place=None):
    """Первое сообщение незнакомому человеку. Дальше ждём его ответа."""
    check_can_meet(user, other)
    with transaction.atomic():
        lock_people(user, other)  # иначе два запроса сразу обошли бы суточный предел
        known = Conversation.objects.filter(**Conversation.pair(user, other)).exists()
        if not known:
            limit = STARTS_PER_DAY if user.date_joined < timezone.now() - DAY else STARTS_FOR_NEWCOMER
            if Conversation.objects.filter(starter=user, created_at__gt=timezone.now() - DAY).count() >= limit:
                raise Refused(_("Сегодня вы уже написали многим. Продолжите завтра."))
        conversation = _conversation(user, other, kind, place, False)
        return _post(conversation, user, text)


def connect(user, other, kind, event="", place=None):
    """Оба согласились (например, на поездку): разговор сразу открыт."""
    with transaction.atomic():
        conversation = _conversation(user, other, kind, place, True)
        if event:
            note(conversation, event)
        return conversation


def note(conversation, event):
    """Запись от самого сайта."""
    now = timezone.now()
    Message.objects.create(conversation=conversation, event=event, created_at=now, expires_at=now + KEEP_TEXT)
    Conversation.objects.filter(pk=conversation.pk).update(updated_at=now)


def waits_for_answer(conversation, user):
    """Человек уже задал вопрос и должен дождаться ответа."""
    return (
        not conversation.is_open and conversation.starter_id == user.pk
        and conversation.messages.alive().filter(author=user).exists()
    )


def send(conversation, user, text="", photo=None, point=None, nonce=None):
    with transaction.atomic():
        lock_people(user)  # суточные пределы общие для всех разговоров человека
        conversation = Conversation.objects.select_for_update().get(pk=conversation.pk)
        return _post(conversation, user, text, photo, point, nonce)


def _post(conversation, user, text, photo=None, point=None, nonce=None):
    """Разговор уже заблокирован."""
    if nonce:
        same = conversation.messages.filter(author=user, nonce=nonce).first()
        if same:
            return same
    other = conversation.other(user)
    if not other.is_active or is_blocked(user, other):
        raise Refused(_("Этому человеку сейчас нельзя написать."))
    if waits_for_answer(conversation, user):
        raise Refused(_("Дождитесь ответа: пока можно отправить только одно сообщение."))
    first = not conversation.is_open and conversation.starter_id == user.pk
    if first:
        if photo or point:
            raise Refused(_("Фото и точку можно отправить, когда вам ответят."))
        try:
            check_public_text(text)
        except ValidationError as error:
            raise Refused(error.message) from None
    now = timezone.now()
    sent_today = Message.objects.filter(author=user, created_at__gt=now - DAY)
    if sent_today.count() >= MESSAGES_PER_DAY:
        raise Refused(_("На сегодня сообщений достаточно. Продолжите завтра."))
    keep = KEEP_POINT if point else KEEP_PHOTO if photo else KEEP_TEXT
    picture = _prepare(photo, sent_today) if photo else None
    message = Message.objects.create(
        conversation=conversation, author=user, text=text, nonce=nonce or None, created_at=now, expires_at=now + keep,
        latitude=round(point[0], 6) if point else None, longitude=round(point[1], 6) if point else None,
    )
    if picture:
        picture.message = message
        picture.save()
    # Ответ и есть согласие разговаривать.
    conversation.is_open = conversation.is_open or conversation.starter_id != user.pk
    conversation.updated_at = now
    conversation.save(update_fields=["is_open", "updated_at"])
    return message


def _prepare(upload, sent_today):
    if sent_today.filter(photo__isnull=False).count() >= PHOTOS_PER_DAY:
        raise Refused(_("На сегодня фотографий достаточно. Продолжите завтра."))
    data = shrink_image(upload, PHOTO_SIDE, PHOTO_QUALITY).read()  # заодно стирает место съёмки из файла
    used = Photo.objects.aggregate(total=Sum("size"))["total"] or 0
    if used + len(data) > PHOTO_BUDGET:
        raise Refused(_("Место для фотографий закончилось. Попробуйте позже, текст отправить можно."))
    with Image.open(BytesIO(data)) as image:
        width, height = image.size
    return Photo(data=data, size=len(data), width=width, height=height)


def complain(author, about, reason, conversation=None, evidence=""):
    """Жалоба сразу блокирует человека для того, кто пожаловался. Пока модератор её не закрыл, вторая не нужна."""
    with transaction.atomic():
        lock_people(author)
        if not Complaint.objects.filter(author=author, about=about, is_done=False).exists():
            _save_complaint(author, about, reason, conversation, evidence)
        block(author, about)


def _save_complaint(author, about, reason, conversation, evidence):
    photo = None
    if conversation:
        member = conversation.members.get(user=author)
        messages = list(conversation.messages.seen_by(member).select_related("author", "photo").order_by("-pk")[:EVIDENCE])
        evidence = "\n".join(
            f"{m.created_at:%d.%m %H:%M} {m.author.username if m.author else 'сайт'}: "
            f"{m.text or m.event or ('[фото]' if hasattr(m, 'photo') else '[точка на карте]')}" for m in reversed(messages)
        )
        photo = next((bytes(m.photo.data) for m in messages if m.author_id == about.pk and hasattr(m, "photo")), None)
    Complaint.objects.create(
        author=author, about=about, about_name=about.username, reason=reason, evidence=evidence, photo=photo,
    )


def block(user, other):
    """Вместе с блокировкой исчезают фото и точки, которые человек успел отправить."""
    with transaction.atomic():
        # Под той же блокировкой, что и отправка: точка, посланная в этот миг, не проскочит.
        talk = Conversation.objects.select_for_update().filter(**Conversation.pair(user, other)).first()
        Block.objects.get_or_create(who=user, whom=other)
        if talk:
            talk.messages.filter(Q(latitude__isnull=False) | Q(photo__isnull=False), author=user).delete()


def clean_up():
    Message.objects.outdated().delete()
    now = timezone.now()
    Conversation.objects.filter(updated_at__lt=now - KEEP_TEXT).delete()
    Complaint.objects.filter(is_done=True, created_at__lt=now - KEEP_COMPLAINT).delete()
