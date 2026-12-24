"""Согласие двух людей и сама поездка. Каждый шаг идёт под блокировкой объявления."""

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.translation import gettext as _

from chat import service as chat
from chat.models import Conversation, Message
from live.models import LINK_LIFE, FamilyLink

from .models import KEEP, SHARE_LIFE, Driver, HitchMatch, HitchPost, RideCredit

MAX_ACTIVE = 3
Status = HitchMatch.Status
Event = Message.Event


def _lock(match_pk, user, statuses, side=None):
    """Поездка, в которой человек участвует, с заблокированным объявлением. None — состояние уже другое."""
    match = HitchMatch.objects.filter(pk=match_pk).values("post_id").first()
    if not match:
        return None
    HitchPost.objects.select_for_update().get(pk=match["post_id"])
    match = HitchMatch.objects.select_related("post", "driver__driver", "passenger").get(pk=match_pk)
    people = {"driver": [match.driver_id], "passenger": [match.passenger_id]}.get(side, [match.driver_id, match.passenger_id])
    return match if user.pk in people and match.status in statuses else None


def propose(user, post, people):
    """Водитель предлагает подвезти или пассажир просится в машину."""
    chat.check_can_meet(user, post.author)
    is_driver = post.kind == HitchPost.Kind.NEED
    with transaction.atomic():
        post = HitchPost.objects.select_for_update().get(pk=post.pk)
        if post.is_closed or post.expires_at <= timezone.now():
            raise chat.Refused(_("Это объявление уже закрыто."))
        if not is_driver and people > post.free_seats:
            raise chat.Refused(_("Столько мест уже нет."))
        driver, passenger = (user, post.author) if is_driver else (post.author, user)
        match, is_new = HitchMatch.objects.get_or_create(
            post=post, driver=driver, passenger=passenger, defaults={"people": post.people if is_driver else people},
        )
        if not is_new:
            if match.status != Status.CANCELLED:
                raise chat.Refused(_("Вы уже отправляли это предложение."))
            match.people = post.people if is_driver else people
            _set(match, Status.NEW, "people")
        return match


def accept(user, match_pk):
    """Согласие автора объявления: открываются номер машины и разговор."""
    with transaction.atomic():
        match = _lock(match_pk, user, [Status.NEW])
        if not match or match.post.author_id != user.pk:
            return None
        chat.check_can_meet(user, match.other(user))
        post = match.post
        if post.is_closed or post.expires_at <= timezone.now():
            raise chat.Refused(_("Это объявление уже закрыто."))
        if post.kind == HitchPost.Kind.OFFER and match.people > post.free_seats:
            raise chat.Refused(_("Столько мест уже нет."))
        # Под блокировкой: после предложения водитель мог сменить машину и потерять отметку модератора.
        car = Driver.objects.select_for_update().filter(user=match.driver_id).first()
        if not car or not car.can_take(post):
            raise chat.Refused(_("Водитель изменил свою карточку. Выберите другое предложение."))
        match.status, match.car, match.plate = Status.AGREED, car.car, car.plate
        match.save(update_fields=["status", "car", "plate"])
        if post.kind == HitchPost.Kind.NEED:
            # Остальные предложения не отклоняем: если поездка сорвётся, они снова станут живыми.
            HitchPost.objects.filter(pk=post.pk).update(is_closed=True)
        chat.connect(user, match.other(user), Conversation.Kind.HITCH, Event.AGREED)
        return match


def decline(user, match_pk):
    with transaction.atomic():
        match = _lock(match_pk, user, [Status.NEW])
        if not match or match.post.author_id != user.pk:
            return None
        return _set(match, Status.DECLINED)


def cancel(user, match_pk):
    """Передумать можно, пока человек не сел в машину. Место у водителя снова свободно."""
    with transaction.atomic():
        match = _lock(match_pk, user, [Status.NEW, Status.AGREED])
        if not match:
            return None
        if match.status == Status.AGREED:
            _tell(match, Event.CANCELLED)
            if match.post.kind == HitchPost.Kind.NEED:
                HitchPost.objects.filter(pk=match.post_id).update(is_closed=False)
        return _set(match, Status.CANCELLED)


def board(user, match_pk, share):
    """«Я в машине» нажимает только пассажир: это его безопасность."""
    with transaction.atomic():
        chat.lock_people(user)  # одновременно человек может выключать ссылку для близких
        match = _lock(match_pk, user, [Status.AGREED], "passenger")
        if not match:
            return None
        match.boarded_at, match.is_shared = timezone.now(), share
        if share:
            # Ссылка для близких должна пережить поездку. Просроченную не оживляем, а выдаём новую.
            now = timezone.now()
            FamilyLink.objects.filter(user=user, expires_at__lte=now).delete()
            FamilyLink.objects.get_or_create(user=user, defaults={"expires_at": now + LINK_LIFE})
            FamilyLink.objects.filter(user=user, expires_at__lt=now + 2 * SHARE_LIFE).update(expires_at=now + 2 * SHARE_LIFE)
        _tell(match, Event.BOARDED)
        return _set(match, Status.BOARDED, "boarded_at", "is_shared")


def arrive(user, match_pk):
    with transaction.atomic():
        match = _lock(match_pk, user, [Status.BOARDED], "passenger")
        if not match:
            return None
        driver = Driver.objects.filter(user=match.driver_id).first()
        if driver:
            # Повторные поездки той же пары в счёт не идут: иначе отметку легко накрутить вдвоём.
            mark = salted_hmac("hitch.credit", f"{match.driver_id}-{match.passenger_id}", algorithm="sha256").hexdigest()
            _credit, is_first = RideCredit.objects.get_or_create(driver=driver, mark=mark)
            if is_first:
                Driver.objects.filter(pk=driver.pk).update(rides=F("rides") + 1)
        match.arrived_at = timezone.now()
        _tell(match, Event.ARRIVED)
        return _set(match, Status.ARRIVED, "arrived_at")


def close(user, post_pk):
    """Автор убирает объявление. Если с кем-то уже договорились, поездка остаётся."""
    with transaction.atomic():
        post = HitchPost.objects.select_for_update().filter(pk=post_pk, author=user).first()
        if not post:
            return False
        if post.matches.filter(status__in=HitchMatch.TOGETHER).exists():
            HitchPost.objects.filter(pk=post.pk).update(is_closed=True)
        else:
            post.delete()
        return True


def publish(user, post):
    """False — у человека уже предельное число объявлений."""
    with transaction.atomic():
        chat.lock_people(user)
        if HitchPost.objects.active().filter(author=user).count() >= MAX_ACTIVE:
            return False
        post.author = user
        post.save()
        return True


def is_driving(user):
    """Прямо сейчас везёт пассажира: до приезда его близкие должны видеть, в какой он машине."""
    return HitchMatch.objects.filter(
        driver=user, status=Status.BOARDED, boarded_at__gt=timezone.now() - SHARE_LIFE,
    ).exists()


def _set(match, status, *fields):
    match.status = status
    match.save(update_fields=["status", *fields])
    return match


def _tell(match, event):
    conversation = Conversation.objects.filter(**Conversation.pair(match.driver, match.passenger)).first()
    if conversation:
        chat.note(conversation, event)


def complain(user, match_pk, reason):
    match = HitchMatch.objects.select_related("post", "driver", "passenger").filter(pk=match_pk).first()
    if not match or user not in (match.driver, match.passenger):
        return None
    evidence = (
        f"Автостоп: {match.post.direction('ru')}, {match.post.day:%d.%m.%Y}, {match.get_status_display()}. "
        f"Водитель {match.driver.username}, машина {match.car} {match.plate}, пассажир {match.passenger.username}."
    )
    with transaction.atomic():
        chat.lock_people(user)
        cancel(user, match_pk)
        chat.complain(user, match.other(user), reason, evidence=evidence)
    return match


def clean_up():
    HitchPost.objects.filter(expires_at__lt=timezone.now() - KEEP).delete()
