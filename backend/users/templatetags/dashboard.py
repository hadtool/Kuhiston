from django import template

from kuhiston import stats

register = template.Library()


@register.inclusion_tag("admin/_dashboard.html")
def dashboard():
    silent, total = stats.roads_without_news()
    return {"waiting": stats.waiting(), "weekly": stats.weekly(), "roads_silent": silent, "roads_total": total}
