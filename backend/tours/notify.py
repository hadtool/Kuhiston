"""Письма о заявках на туры."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils import translation
from django.utils.translation import gettext as _

from booking.notify import send_letter
from kuhiston import brand
from push.service import tell


def _details(request_obj, language):
    return [
        request_obj.tour.get_name(language),
        f"{request_obj.start_date:%d.%m.%Y}" if request_obj.start_date else None,
        _("Человек: %s") % request_obj.people,
    ]


def notify_agency(request_obj, cancelled, make_url):
    agency = request_obj.tour.agency
    tell(agency.owner, "tour_request")
    address = agency.email or (agency.owner.email if agency.owner else "")
    if not address:
        return False
    language = agency.owner.language if agency.owner else settings.LANGUAGE_CODE
    with translation.override(language):
        subject = _("%s: турист отменил заявку") if cancelled else _("%s: новая заявка на тур")
        return send_letter(address, subject % brand.APP_NAME, [
            *_details(request_obj, language), f"{request_obj.tourist_name}: {request_obj.tourist_contact}", request_obj.notes,
            "", _("Все заявки:"), make_url("tours:cabinet", language),
        ], request_obj)


def notify_traveller(request_obj, confirmed, make_url):
    tell(request_obj.tourist, "answer")
    address = request_obj.tourist_contact
    try:
        validate_email(address)
    except ValidationError:
        address = request_obj.tourist.email if request_obj.tourist else ""
    if not address:
        return False
    language = request_obj.tourist.language if request_obj.tourist else settings.LANGUAGE_CODE
    with translation.override(language):
        status = request_obj.Status.CONFIRMED if confirmed else request_obj.Status.REJECTED
        return send_letter(address, f"{brand.APP_NAME}: {status.label}", [
            *_details(request_obj, language),
            _("Агентство подтвердило заявку. Договоритесь о деталях и попросите договор.") if confirmed
            else _("Агентство не сможет вас взять. Посмотрите другие туры."),
            request_obj.tour.agency.phone if confirmed else None,
            "", _("Ваши заявки:"), make_url("booking:my_requests", language),
        ], request_obj)
