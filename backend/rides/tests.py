from datetime import timedelta

from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from kuhiston.testing import LanguageTestCase
from users.models import User

from .models import RideLine, RideReport


class RideTests(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.line = RideLine.objects.get(name_ru="Душанбе — Хорог")
        self.url = reverse("rides:list")
        self.today = timezone.localdate()

    def tell(self, name="anna", **extra):
        self.client.force_login(User.objects.get_or_create(username=name)[0])
        return self.client.post(self.url, {
            "line": self.line.pk, "travelled_on": self.today, "vehicle": "jeep", "price": 400, "departure": "Автостанция", "hours": 14, **extra,
        })

    def test_usual_price_ignores_one_strange_report(self):
        for name, price in [("a", 400), ("b", 420), ("c", 5000)]:
            self.assertRedirects(self.tell(name, price=price, waited=60), self.url)
        page = self.client.get(self.url)
        self.assertContains(page, "<strong>420 сомони</strong>")
        self.assertContains(page, "400–5000")
        self.assertContains(page, "Автостанция")

    def test_same_day_report_is_corrected_not_repeated(self):
        self.tell()
        self.tell(price=350)
        self.assertEqual(RideReport.objects.get().price, 350)

    def test_old_future_and_rude_reports(self):
        for day in (self.today + timedelta(days=1), self.today - timedelta(days=200)):
            self.assertEqual(self.tell(travelled_on=day).status_code, 200)
        self.assertFalse(RideReport.objects.exists())
        self.tell(departure="Дурак водитель")
        self.assertTrue(RideReport.objects.get().is_hidden)
        self.tell()
        self.assertTrue(RideReport.objects.get().is_hidden)
        self.assertNotContains(self.client.get(self.url), "<strong>400")

    def test_guest_is_asked_to_log_in(self):
        self.assertIn("/users/login/", self.client.post(self.url, {}).url)
