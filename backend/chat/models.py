"""Переписка внутри сайта: один разговор на пару людей.

Написать можно не кому угодно, а только тому, кто сам открылся: ответил «спросите меня»,
разместил объявление или принял заявку. Телефоны при этом раскрывать не нужно.
Фотографии лежат в базе: диск бесплатного сервера стирается, а папка media открыта всем.
"""

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from places.models import Place

KEEP_TEXT = timedelta(days=30)
KEEP_PHOTO = timedelta(days=7)
KEEP_POINT = timedelta(hours=3)  # точка нужна, чтобы встретиться, потом она только вредит
KEEP_COMPLAINT = timedelta(days=30)  # после того как модератор её закрыл


class ConversationQuerySet(models.QuerySet):
    def of(self, user):
        return self.filter(members__user=user)

    def unread_by(self, user):
        """Разговоры, где есть непрочитанное от собеседника."""
        news = Message.objects.alive().filter(conversation=OuterRef("conversation"), pk__gt=OuterRef("last_read")).exclude(
            author=user,
        )
        return self.filter(pk__in=Member.objects.filter(user=user).filter(Exists(news)).values("conversation"))


class Conversation(models.Model):
    class Kind(models.TextChoices):
        PLACE = "place", _("Вопрос о месте")
        COMPANION = "companion", _("Попутчики")
        HITCH = "hitch", _("Автостоп")
        STAY = "stay", _("Гостеприимство")

    # Пара людей: сначала тот, у кого номер меньше. Так на двоих всегда один разговор.
    low = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    high = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=12, choices=Kind.choices, verbose_name="о чём")
    place = models.ForeignKey(Place, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="место")
    starter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+", verbose_name="кто начал")
    # Пока собеседник не ответил, начавший может отправить только одно сообщение.
    is_open = models.BooleanField(default=False, verbose_name="собеседник ответил")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = ConversationQuerySet.as_manager()

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "разговор"
        verbose_name_plural = "разговоры"
        constraints = [
            models.UniqueConstraint(fields=["low", "high"], name="chat_pair_once"),
            models.CheckConstraint(condition=Q(low__lt=F("high")), name="chat_pair_order"),
        ]

    @staticmethod
    def pair(one, two):
        low, high = sorted([one, two], key=lambda person: person.pk)
        return {"low": low, "high": high}

    def other(self, user):
        return self.high if self.low_id == user.pk else self.low

    def name_for(self, user):
        """Имя собеседника. Кто отвечает на вопросы о месте, остаётся без имени, пока сам не ответит."""
        if self.kind == self.Kind.PLACE and not self.is_open and self.starter_id == user.pk:
            return gettext("Путешественник")
        return self.other(user).public_name

    def __str__(self):
        return f"{self.get_kind_display()} {self.low_id}-{self.high_id}"


class Member(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_members")
    last_read = models.PositiveBigIntegerField(default=0)
    cleared = models.PositiveBigIntegerField(default=0)  # «удалить у себя»: старше этого номера не показываем
    is_notified = models.BooleanField(default=False)  # письмо о новом уже ушло, второго не шлём
    seen_at = models.DateTimeField(null=True, blank=True)  # когда разговор был открыт: пишем с точностью до минуты

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conversation", "user"], name="chat_member_once")]


class MessageQuerySet(models.QuerySet):
    def alive(self):
        return self.filter(expires_at__gt=timezone.now())

    def outdated(self):
        return self.filter(expires_at__lte=timezone.now())

    def seen_by(self, member):
        return self.alive().filter(conversation=member.conversation_id, pk__gt=member.cleared)


class Message(models.Model):
    class Event(models.TextChoices):
        """Записи самого сайта, их текст переводится на язык читателя."""

        AGREED = "agreed", _("Вы договорились о поездке. Уточните место и время.")
        BOARDED = "boarded", _("Пассажир сел в машину.")
        ARRIVED = "arrived", _("Пассажир доехал.")
        CANCELLED = "cancelled", _("Поездка отменена.")

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, related_name="chat_messages")
    text = models.CharField(max_length=1000, blank=True)
    event = models.CharField(max_length=12, choices=Event.choices, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    # Номер от браузера: на плохой связи одно сообщение уходит дважды.
    nonce = models.CharField(max_length=40, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField(db_index=True)

    objects = MessageQuerySet.as_manager()

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["conversation", "author", "nonce"], name="chat_message_once")]


class Photo(models.Model):
    message = models.OneToOneField(Message, on_delete=models.CASCADE, related_name="photo")
    data = models.BinaryField()
    size = models.PositiveIntegerField()
    width = models.PositiveSmallIntegerField()
    height = models.PositiveSmallIntegerField()


class BlockQuerySet(models.QuerySet):
    def between(self, one, two):
        return self.filter(Q(who=one, whom=two) | Q(who=two, whom=one))


class Block(models.Model):
    who = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocks")
    whom = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocked_by")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = BlockQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["who", "whom"], name="chat_block_once"),
            models.CheckConstraint(condition=~Q(who=F("whom")), name="chat_block_not_self"),
        ]


class Complaint(models.Model):
    """Жалоба. Модератор видит только приложенный отрывок, а не всю переписку."""

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="complaints_sent", verbose_name="кто жалуется",
    )
    about = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="complaints_received", verbose_name="на кого",
    )
    about_name = models.CharField(max_length=150, verbose_name="логин на момент жалобы")
    reason = models.CharField(max_length=500, blank=True, verbose_name="что случилось")
    evidence = models.TextField(blank=True, verbose_name="отрывок переписки")
    photo = models.BinaryField(null=True, blank=True, verbose_name="последнее фото")
    is_done = models.BooleanField(default=False, db_index=True, verbose_name="разобрано")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="когда")

    class Meta:
        ordering = ["is_done", "-created_at"]
        verbose_name = "жалоба на человека"
        verbose_name_plural = "жалобы на людей"

    def __str__(self):
        return f"Жалоба на {self.about_name}"
