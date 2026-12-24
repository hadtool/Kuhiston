"""Какие проблемные участки лежат на пути поездки."""

from math import cos, hypot, radians

from django.db.models import Prefetch

from kuhiston.routing import route_path

from .models import RoadReport, RoadSegment

NEAR_KM = 1.0  # точка снята с самой дороги; запас на упрощение линии
KM_PER_DEGREE = 111.32


def bad_segments(country):
    """[(участок, отчёт)] — где последний свежий отчёт говорит «закрыто» или «трудно»."""
    visible = RoadReport.objects.filter(is_hidden=False)
    segments = RoadSegment.objects.filter(country=country, reports__isnull=False).distinct().prefetch_related(
        Prefetch("reports", queryset=visible, to_attr="visible_reports"),
    )
    latest = [(segment, segment.visible_reports[0]) for segment in segments if segment.visible_reports]
    return [(s, r) for s, r in latest if r.is_fresh and r.status != RoadReport.Status.OPEN]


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


def problems_on_the_way(points, country):
    """Плохие участки на дороге через точки [(lat, lng), ...]."""
    bad = bad_segments(country)
    if not bad or len(points) < 2:
        return []  # обычный случай: дорогу лишний раз не запрашиваем
    path = route_path(points)
    if path["source"] != "osrm":
        return bad  # настоящей линии нет — лучше предупредить обо всех
    lines = [leg["coordinates"] for leg in path["legs"]]
    return [
        (segment, report) for segment, report in bad
        if any(_passes(line, point) for point in segment.get_checkpoints() for line in lines)
    ]
