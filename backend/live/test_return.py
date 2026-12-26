from datetime import timedelta

from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from kuhiston.testing import LanguageTestCase
from users.models import User

from .models import FamilyLink, SafeReturn


class SafeReturnTests(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user("walker", password="x")
        self.client.force_login(self.user)
        self.url = reverse("live:return")

    def plan(self, hours=5, **extra):
        due = timezone.localtime() + timedelta(hours=hours)
        return self.client.post(self.url, {"route": "Артуч, озёра", "signs": "красная куртка", "due_at": f"{due:%Y-%m-%dT%H:%M}", **extra})

    def family(self, name="family"):
        # Близкие открывают ссылку без входа.
        return Client().get(reverse(f"live:{name}", args=[FamilyLink.objects.get().token]))

    def late(self, **ago):
        SafeReturn.objects.update(due_at=timezone.now() - timedelta(**ago))

    def test_family_sees_every_stage(self):
        self.assertRedirects(self.plan(), self.url)
        self.assertContains(self.family(), "Обещал(а) отметиться")
        self.late(hours=2)
        page = self.family()
        self.assertContains(page, "Время вышло, а отметки нет")
        self.assertContains(page, "красная куртка")
        self.assertContains(page, "tel:112")
        self.assertContains(self.client.get(self.url), "С вами всё хорошо?")
        self.client.post(reverse("live:return_done"))
        page = self.family()
        self.assertContains(page, "Отметился(ась), всё хорошо")
        self.assertNotContains(page, "красная куртка")

    def test_calendar_rings_without_our_server(self):
        self.plan()
        for page, alarm in [(self.family("family_remind"), "TRIGGER:PT30M"), (self.client.get(reverse("live:return_remind")), "TRIGGER:-PT30M")]:
            self.assertEqual(page["Content-Type"], "text/calendar; charset=utf-8")
            self.assertContains(page, alarm)
            self.assertNotContains(page, "красная")
        self.client.post(reverse("live:return_done"))
        self.assertEqual(self.family("family_remind").status_code, 404)

    def test_changing_time_keeps_the_link(self):
        self.plan()
        token = FamilyLink.objects.get().token
        self.plan(hours=9)
        self.assertEqual((SafeReturn.objects.count(), FamilyLink.objects.get().token), (1, token))

    def test_link_outlives_the_deadline(self):
        self.plan(hours=24 * 29)
        for _turn in range(2):
            self.assertGreater(FamilyLink.objects.get().expires_at, SafeReturn.objects.get().due_at + timedelta(days=13))
            self.client.post(reverse("live:link"), {"action": "create"})
        self.client.post(reverse("live:link"), {"action": "off"})
        self.assertContains(self.client.get(self.url), "Ссылка для близких выключена")

    def test_wrong_time(self):
        for hours in (-3, 0, 24 * 31):
            self.assertEqual(self.plan(hours).status_code, 200)
        self.assertFalse(SafeReturn.objects.exists())

    def test_stranger_sees_nothing(self):
        self.plan()
        self.assertEqual(Client().get(self.url).status_code, 302)
        other = Client()
        other.force_login(User.objects.create_user("other", password="x"))
        self.assertNotContains(other.get(self.url), "Артуч, озёра")
        self.assertEqual(other.get(reverse("live:return_remind")).status_code, 404)
        self.assertEqual(Client().get(reverse("live:family_remind", args=["x" * 32])).status_code, 404)

    def test_old_records_disappear(self):
        self.plan()
        self.late(days=13)
        SafeReturn.forget_old()
        self.assertTrue(SafeReturn.objects.exists())  # спасателям маршрут ещё может понадобиться
        self.late(days=15)
        SafeReturn.forget_old()
        self.assertFalse(SafeReturn.objects.exists())
