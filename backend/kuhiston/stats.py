"""Сводка для основателя на главной странице админки: что ждёт ответа и как идут дела."""

from datetime import timedelta

from django.db.models import Count, Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone

from booking.models import BookingObject, BookingRequest
from chat.models import Complaint, Conversation
from companions.models import CompanionPost
from hitch.models import Driver, HitchMatch, HitchPost
from hosting.models import Host, StayReport, StayRequest
from places.models import Place
from rides.models import RideReport
from roads.models import FRESH_DAYS, RoadReport, RoadSegment
from routes.models import Route
from tours.models import Agency, Tour, TourRequest
from users.models import User

WEEKS = 4
SILENCE = timedelta(days=2)  # столько турист готов ждать ответа


def waiting():
    """[(что, сколько, ссылка)] — только то, что требует действия."""
    silent = BookingRequest.objects.filter(status="new", created_at__lt=timezone.now() - SILENCE).count()
    rows = [
        ("Объявления на проверке", BookingObject.objects.filter(moderation_status="pending").count(),
         reverse("admin:booking_bookingobject_changelist") + "?moderation_status__exact=pending"),
        ("Места на проверке", Place.objects.filter(moderation_status="pending").count(),
         reverse("admin:places_place_changelist") + "?moderation_status__exact=pending"),
        ("Маршруты на проверке", Route.objects.filter(moderation_status="pending").count(),
         reverse("admin:routes_route_changelist") + "?moderation_status__exact=pending"),
        ("Скрытые отчёты о дорогах", RoadReport.objects.filter(is_hidden=True).count(),
         reverse("admin:roads_roadreport_changelist") + "?is_hidden__exact=1"),
        ("Скрытые рассказы об общих такси", RideReport.objects.filter(is_hidden=True).count(),
         reverse("admin:rides_ridereport_changelist") + "?is_hidden__exact=1"),
        ("Попутчики: скрытые и с жалобами", CompanionPost.objects.active().filter(Q(is_hidden=True) | Q(reported_by__isnull=False)).distinct().count(),
         reverse("admin:companions_companionpost_changelist")),
        ("Жалобы на людей в переписке и автостопе", Complaint.objects.filter(is_done=False).count(),
         reverse("admin:chat_complaint_changelist") + "?is_done__exact=0"),
        ("Жалобы на встречи в гостях", StayReport.objects.filter(is_done=False).count(),
         reverse("admin:hosting_stayreport_changelist") + "?is_done__exact=0"),
        ("Водители автостопа без проверки", Driver.objects.filter(is_checked=False).count(),
         reverse("admin:hitch_driver_changelist") + "?is_checked__exact=0"),
        ("Хозяева ждут звонка модератора", Host.objects.filter(moderation_status="pending").count(),
         reverse("admin:hosting_host_changelist") + "?moderation_status__exact=pending"),
        ("Турагентства на проверке", Agency.objects.filter(moderation_status="pending").count(),
         reverse("admin:tours_agency_changelist") + "?moderation_status__exact=pending"),
        ("Туры на проверке", Tour.objects.filter(moderation_status="pending").count(),
         reverse("admin:tours_tour_changelist") + "?moderation_status__exact=pending"),
        ("Заявки на туры без ответа больше двух дней",
         TourRequest.objects.filter(status="new", created_at__lt=timezone.now() - SILENCE).count(),
         reverse("admin:tours_tourrequest_changelist") + "?status__exact=new"),
        ("Заявки без ответа больше двух дней", silent,
         reverse("admin:booking_bookingrequest_changelist") + "?status__exact=new"),
    ]
    return [row for row in rows if row[1]]


def _by_week(queryset, now, field="created_at", **conditions):
    """Количество за каждую из последних недель одним запросом, свежая неделя первой."""
    counts = queryset.aggregate(**{
        f"w{n}": Count("pk", filter=Q(**conditions, **{
            f"{field}__gt": now - timedelta(days=7 * (n + 1)), f"{field}__lte": now - timedelta(days=7 * n),
        })) for n in range(WEEKS)
    })
    return [counts[f"w{n}"] for n in range(WEEKS)]


def weekly():
    now = timezone.now()
    requests = _by_week(BookingRequest.objects.all(), now)
    confirmed = _by_week(BookingRequest.objects.all(), now, status="confirmed")
    return [
        ("Новые пользователи", _by_week(User.objects.all(), now, "date_joined")),
        ("Новые объявления", _by_week(BookingObject.objects.all(), now)),
        ("Заявки туристов", requests),
        ("Из них подтверждены", [
            f"{done} ({round(done / total * 100)}%)" if total else "—" for done, total in zip(confirmed, requests)
        ]),
        ("Заявки на туры", _by_week(TourRequest.objects.all(), now)),
        ("Просьбы о гостеприимстве", _by_week(StayRequest.objects.all(), now)),
        ("Поиски попутчиков", _by_week(CompanionPost.objects.all(), now)),
        ("Новые разговоры", _by_week(Conversation.objects.all(), now)),
        ("Объявления автостопа", _by_week(HitchPost.objects.all(), now)),
        ("Поездки автостопом", _by_week(HitchMatch.objects.all(), now, "boarded_at")),
        ("Рассказы об общих такси", _by_week(RideReport.objects.all(), now)),
        ("Отчёты о дорогах", _by_week(RoadReport.objects.all(), now)),
    ]


def roads_without_news():
    """Сколько дорог открытых стран осталось без свежего отчёта."""
    roads = RoadSegment.objects.filter(country__is_active=True)
    fresh = RoadReport.objects.filter(
        segment=OuterRef("pk"), is_hidden=False, travelled_on__gte=timezone.localdate() - timedelta(days=FRESH_DAYS),
    )
    return roads.filter(~Exists(fresh)).count(), roads.count()
