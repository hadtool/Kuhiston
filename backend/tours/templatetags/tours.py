from django import template

register = template.Library()


@register.filter
def tour_price(tour, language):
    return tour.get_price(language)


@register.filter
def tour_included(tour, language):
    return tour.get_included(language)
