from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from booking.models import BookingObject
from routes.models import Route
from tours.models import Tour

from .collections import all_collections
from .models import Place, Region


class PlaceSitemap(Sitemap):
    changefreq = "weekly"
    i18n = alternates = x_default = True

    def items(self):
        return Place.objects.published().order_by("pk")

    def lastmod(self, place):
        return place.updated_at


class RegionSitemap(Sitemap):
    i18n = alternates = x_default = True

    def items(self):
        return Region.objects.with_places()


class CollectionSitemap(Sitemap):
    i18n = alternates = x_default = True

    def items(self):
        return all_collections()


class RouteSitemap(Sitemap):
    i18n = alternates = x_default = True

    def items(self):
        return Route.objects.published().order_by("pk")

    def lastmod(self, route):
        return route.updated_at


class BookingSitemap(Sitemap):
    i18n = alternates = x_default = True

    def items(self):
        return BookingObject.objects.visible().order_by("pk")

    def lastmod(self, obj):
        return obj.updated_at


class PageSitemap(Sitemap):
    i18n = alternates = x_default = True

    def items(self):
        return ["home", "first", "places:list", "routes:list", "trips:plan", "roads:list", "rides:list", "companions:list", "hitch:list", "tours:list", "live:map", "hosting:list", "hosting:edit", "tours:agency_edit", "more", "places:volunteers", "before", "privacy", "sos", "booking:object_list", "booking:object_add"] + (["donate"] if settings.DONATE_URL else [])

    def location(self, name):
        return reverse(name)


class TourSitemap(Sitemap):
    i18n = alternates = x_default = True

    def items(self):
        return Tour.objects.visible().filter(agency__is_demo=False).order_by("pk")

    def lastmod(self, tour):
        return tour.updated_at


SITEMAPS = {"places": PlaceSitemap, "regions": RegionSitemap, "collections": CollectionSitemap, "routes": RouteSitemap, "booking": BookingSitemap, "tours": TourSitemap, "pages": PageSitemap}
