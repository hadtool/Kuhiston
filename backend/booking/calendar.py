"""Подтверждённая заявка файлом .ics: дата поездки попадает в календарь телефона."""

import re
from datetime import UTC

from django.http import HttpResponse


def _escape(text):
    return re.sub(r"([\\;,])", r"\\\1", text).replace("\r", "").replace("\n", "\\n")


def _fold(line):
    """RFC 5545: строка не длиннее 75 байт, и букву посередине резать нельзя."""
    parts, current = [], ""
    for char in line:
        if len((current + char).encode()) > 73:
            parts.append(current)
            current = ""
        current += char
    return "\r\n ".join([*parts, current])


def booking_calendar(request_obj, *, title, description):
    place = request_obj.booking_object
    start, end = request_obj.stay
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Kuhiston//Booking//RU", "BEGIN:VEVENT",
        f"UID:booking-{request_obj.pk}@kuhiston",
        f"DTSTAMP:{request_obj.updated_at.astimezone(UTC):%Y%m%dT%H%M%SZ}",
        f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}",
        f"SUMMARY:{_escape(title)}", f"DESCRIPTION:{_escape(description)}",
        f"GEO:{place.latitude};{place.longitude}", f"LOCATION:{place.latitude}\\, {place.longitude}",
        "END:VEVENT", "END:VCALENDAR",
    ]
    response = HttpResponse("\r\n".join(map(_fold, lines)) + "\r\n", content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="kuhiston-{request_obj.pk}.ics"'
    return response
