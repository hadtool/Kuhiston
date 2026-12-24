"""Какие проблемные участки лежат на пути поездки."""

from math import cos, hypot, radians

from django.db.models import Prefetch

from kuhiston.routing import route_path

from .models import RoadReport, RoadSegment

NEAR_KM = 1.0  # точка снята с самой дороги; запас на упрощение линии
KM_PER_DEGREE = 111.32


def _with_fresh_report(country):
    """[(участок, последний отчёт, если он свежий)] по всей стране."""
    visible = RoadReport.objects.filter(is_hidden=False)
    segments = RoadSegment.objects.filter(country=country).prefetch_related(
        Prefetch("reports", queryset=visible, to_attr="visible_reports"),
    )
    latest = [(segment, next(iter(segment.visible_reports), None)) for segment in segments]
    return [(segment, report if report and report.is_fresh else None) for segment, report in latest]


def bad_segments(country):
    return [(segment, report) for segment, report in _with_fresh_report(country) if is_bad(report)]


def _passes(line, point):
    """Проходит ли ломаная [(lng, lat), ...] рядом с точкой (lat, lng)."""
    lat, lng = point
    scale = KM_PER_DEGREE * cos(radians(lat))
    flat = [((x - lng) * scale, (y - lat) * KM_PER_DEGREE) for x, y in line]
    for (ax, ay), (bx, by) in zip(flat, flat[1:]):
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = min(max(-(ax * dx + ay * dy) / length, 0), 1) if length else 0
        if hypot(ax + t * dx, ay + t * dy) <= NEAR_KM:
            return True
    return False


def roads_on_the_way(points, country):
    """[(участок, последний свежий отчёт или None)] на дороге через точки; None — пути не знаем."""
    segments = _with_fresh_report(country)
    if not segments or len(points) < 2:
        return []
    path = route_path(points)
    if path["source"] != "osrm":
        return None
    lines = [leg["coordinates"] for leg in path["legs"]]
    return [
        (segment, report) for segment, report in segments
        if any(_passes(line, point) for point in segment.get_checkpoints() for line in lines)
    ]


def is_bad(report):
    return report is not None and report.status != RoadReport.Status.OPEN
