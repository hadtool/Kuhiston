from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from routes.models import Route

from .models import Place


class PlaceSitemap(Sitemap):
    changefreq = "weekly"
    i18n = alternates = x_default = True

    def items(self):
        return Place.objects.published().order_by("pk")

    def lastmod(self, place):
        return place.updated_at


class RouteSitemap(Sitemap):
    i18n = alternates = x_default = True

    def items(self):
        return Route.objects.filter(moderation_status=Route.ModerationStatus.PUBLISHED).order_by("pk")

    def lastmod(self, route):
        return route.updated_at


class PageSitemap(Sitemap):
    i18n = alternates = x_default = True

    def items(self):
        return ["home", "places:list", "routes:list", "trips:plan", "sos", "booking:object_list", "donate"]

    def location(self, name):
        return reverse(name)


SITEMAPS = {"places": PlaceSitemap, "routes": RouteSitemap, "pages": PageSitemap}
