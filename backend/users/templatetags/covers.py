"""Обложка-силуэт гор для мест без фотографий.

Рисунок зависит от самого места: чем выше точка, тем острее и выше хребты,
выше 3000 м появляется снег, а палитра задаётся категорией. Один и тот же id
всегда даёт один и тот же рисунок.
"""

import json
import random

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()

WIDTH, HEIGHT = 400, 220
# небо сверху, небо снизу, дальний хребет, средний, ближний
PALETTES = {
    "historical": ("#e9b872", "#f7e3c0", "#c08a5a", "#8a5a44", "#3d2c3a"),
    "nature": ("#8fc7d6", "#e3f1ec", "#6ea3a8", "#3f7480", "#1c3d4f"),
    "culture": ("#e7a08a", "#f9e2d0", "#b96a6a", "#7d4460", "#33264a"),
    "religious": ("#a9b7e0", "#ecebf7", "#7f88bd", "#4f5791", "#232a55"),
    "hot_spring": ("#f0c39a", "#fdf0dc", "#8fb3a5", "#4d8078", "#1f4a4d"),
}
DEFAULT_PALETTE = ("#dba24f", "#f7ead0", "#8d93ad", "#4a5a83", "#1a2740")


def _ridge(rng, base, amplitude, steps):
    """Точки хребта слева направо: пики чередуются с сёдлами."""
    points = []
    for i in range(steps + 1):
        x = WIDTH * i / steps
        peak = i % 2 == 1
        y = base - amplitude * (rng.uniform(0.65, 1.0) if peak else rng.uniform(0.05, 0.35))
        points.append((x, y))
    return points


def _path(points):
    line = " ".join(f"L{x:.0f} {y:.0f}" for x, y in points)
    return f"M0 {HEIGHT} {line} L{WIDTH} {HEIGHT}Z"


def _snow(points, amplitude):
    caps = []
    for left, peak, right in zip(points[0::2], points[1::2], points[2::2]):
        depth = amplitude * 0.22
        def edge(side):
            share = min(depth / max(side[1] - peak[1], 1), 1)
            return peak[0] + (side[0] - peak[0]) * share, peak[1] + (side[1] - peak[1]) * share
        (lx, ly), (rx, ry) = edge(left), edge(right)
        mx = (lx + rx) / 2
        caps.append(f"M{peak[0]:.0f} {peak[1]:.0f}L{lx:.0f} {ly:.0f}L{mx:.0f} {(ly + ry) / 2 - depth * 0.35:.0f}L{rx:.0f} {ry:.0f}Z")
    return "".join(caps)


@register.simple_tag
def place_cover(place):
    rng = random.Random(place.pk)
    sky_top, sky_bottom, *layers = PALETTES.get(place.category.code, DEFAULT_PALETTE)
    elevation = max(place.elevation_m or 800, 0)
    height = 28 + min(elevation, 4500) / 4500 * 105
    shapes = []
    for depth, color in enumerate(layers):
        amplitude = height * (1 - depth * 0.28)
        points = _ridge(rng, 150 + depth * 28, amplitude, 6 + depth * 2)
        shapes.append(f'<path fill="{color}" d="{_path(points)}"/>')
        if depth == 0 and elevation >= 3000:
            shapes.append(f'<path fill="#fff" opacity=".85" d="{_snow(points, amplitude)}"/>')
    sun_x, sun_y = rng.randint(60, WIDTH - 60), rng.randint(34, 62)
    return format_html(
        '<svg class="cover" viewBox="0 0 {} {}" preserveAspectRatio="xMidYMax slice" aria-hidden="true">'
        '<defs><linearGradient id="sky{}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{}"/>'
        '<stop offset="1" stop-color="{}"/></linearGradient></defs>'
        '<rect width="100%" height="100%" fill="url(#sky{})"/>'
        '<circle cx="{}" cy="{}" r="17" fill="#fff" opacity=".75"/>{}</svg>',
        WIDTH, HEIGHT, place.pk, sky_top, sky_bottom, place.pk, sun_x, sun_y, mark_safe("".join(shapes)),
    )


@register.simple_tag
def json_ld(data):
    """Разметка schema.org в <script>. «<» экранируем: описания пишут волонтёры."""
    text = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return format_html('<script type="application/ld+json">{}</script>', mark_safe(text))
