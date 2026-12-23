from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .models import Place


class PlaceSitemap(Sitemap):
    changefreq = "weekly"

    def items(self):
        return Place.objects.published().order_by("pk")

    def lastmod(self, place):
        return place.updated_at


class PageSitemap(Sitemap):
    def items(self):
        return ["home", "places:list", "trips:plan", "sos", "booking:object_list", "donate"]

    def location(self, name):
        return reverse(name)


SITEMAPS = {"places": PlaceSitemap, "pages": PageSitemap}
