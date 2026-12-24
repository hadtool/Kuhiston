from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from booking.account import delete_account
from kuhiston.testing import LanguageTestCase
from places.models import City
from users.models import User

from .models import Host, StayReport, StayRequest, StayReview

ABOUT = "Учитель из Хорога, люблю горы, чай и долгие разговоры о книгах."


class HostingTestCase(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.owner = User.objects.create_user("owner", "owner@example.com", "x")
        self.guest = User.objects.create_user("guest", "guest@example.com", "x")
        self.host = Host.objects.create(
            owner=self.owner, name="Нигора", city=City.objects.get(code="khorog"), household="family", offers=["bed", "meal"],
            guests_max=2, languages="English", about=ABOUT, address="улица Тайная, 7", contact="+992900000011", moderation_status="published",
        )
        self.day = timezone.localdate() + timedelta(days=5)
        self.page = reverse("hosting:requests")

    def data(self, **extra):
        return {
            "name": "Анна", "arrive": self.day, "nights": 2, "people": 1, "message": ABOUT, "contact": "+992900000022", "adult": "on", **extra,
        }

    def ask(self, **extra):
        self.client.force_login(self.guest)
        return self.client.post(self.host.get_absolute_url(), self.data(**extra))

    def answer(self, answer="accept", pk=None):
        self.client.force_login(self.owner)
        return self.client.post(reverse("hosting:answer", args=[pk or StayRequest.objects.latest("pk").pk, answer]))

    def see(self, person, url=None):
        self.client.force_login(person)
        return self.client.get(url or self.page)


class PrivacyTests(HostingTestCase):
    def test_address_opens_only_to_the_accepted_guest_and_only_until_the_visit_ends(self):
        self.ask()
        secrets = ("улица Тайная", "+992900000011")
        for url in (reverse("hosting:list"), self.host.get_absolute_url(), self.page):
            for secret in secrets:
                self.assertNotContains(self.see(self.guest, url), secret)
        self.assertNotContains(self.see(self.owner), "+992900000022")
        self.answer()
        for secret in secrets:
            self.assertContains(self.see(self.guest), secret)
        self.assertContains(self.see(self.owner), "+992900000022")
        for letter in mail.outbox:
            for secret in (*secrets, "+992900000022"):
                self.assertNotIn(secret, letter.body)
        StayRequest.objects.update(arrive=timezone.localdate() - timedelta(days=9))
        self.assertNotContains(self.see(self.guest), "улица Тайная")
        StayRequest.objects.update(arrive=timezone.localdate() - timedelta(days=40))
        cache.clear()
        self.see(self.owner)
        self.assertEqual(StayRequest.objects.get().contact, "—")

    def test_host_page_needs_login_and_moderation(self):
        self.assertIn("/users/login/", self.client.get(self.host.get_absolute_url()).url)
        for change in ({"moderation_status": "pending"}, {"moderation_status": "published", "is_open": False}):
            Host.objects.update(**change)
            self.assertEqual(self.see(self.guest, self.host.get_absolute_url()).status_code, 404)
            self.assertNotContains(self.client.get(reverse("hosting:list")), "Нигора")


class RequestTests(HostingTestCase):
    def test_bad_requests_are_refused(self):
        for bad in ({"adult": ""}, {"message": "привет"}, {"people": 3}, {"nights": 30}, {"arrive": timezone.localdate() - timedelta(days=1)}, {"contact": "x"}):
            with self.subTest(bad):
                self.assertEqual(self.ask(**bad).status_code, 200)
        self.assertFalse(StayRequest.objects.exists())
        self.client.force_login(self.owner)
        self.client.post(self.host.get_absolute_url(), self.data())
        self.assertFalse(StayRequest.objects.exists())

    def test_one_open_request_per_host_and_a_daily_limit(self):
        self.ask()
        self.ask()
        self.assertEqual(StayRequest.objects.count(), 1)
        StayRequest.objects.update(status="declined")
        with mock.patch("hosting.views.REQUESTS_PER_DAY", 1):
            self.ask()
        self.assertEqual(StayRequest.objects.count(), 1)

    def test_only_the_host_answers_and_both_can_cancel(self):
        self.ask()
        request_obj = StayRequest.objects.get()
        answer = reverse("hosting:answer", args=[request_obj.pk, "accept"])
        self.assertEqual(self.client.post(answer).status_code, 404)
        stranger = User.objects.create_user("stranger", password="x")
        self.client.force_login(stranger)
        for name in ("cancel", "review", "report"):
            self.assertEqual(self.client.post(reverse(f"hosting:{name}", args=[request_obj.pk])).status_code, 404)
        self.answer()
        self.assertEqual(mail.outbox[-1].to, ["guest@example.com"])
        self.client.post(reverse("hosting:cancel", args=[request_obj.pk]))
        request_obj.refresh_from_db()
        self.assertEqual(request_obj.status, "cancelled")
        self.assertEqual(len(mail.outbox), 3)

    def test_reviews_wait_for_each_other(self):
        self.ask()
        self.answer()
        request_obj = StayRequest.objects.get()
        review = reverse("hosting:review", args=[request_obj.pk])
        self.client.post(review, {"is_good": "1", "text": "Рано"})
        self.assertFalse(StayReview.objects.exists())
        StayRequest.objects.update(arrive=timezone.localdate())
        self.client.force_login(self.guest)
        self.client.post(review, {"is_good": "0", "text": "Просили денег"})
        self.client.post(review, {"is_good": "1", "text": "Второй раз"})
        self.assertNotContains(self.see(self.guest, self.host.get_absolute_url()), "Просили денег")
        self.client.force_login(self.owner)
        self.client.post(review, {"is_good": "1", "text": "Вежливая гостья"})
        self.assertContains(self.see(self.guest, self.host.get_absolute_url()), "Просили денег")
        self.assertNotContains(self.client.get(self.host.get_absolute_url()), "Вежливая гостья")
        self.assertContains(self.see(self.owner), "Вежливая гостья")
        self.assertEqual(StayReview.objects.count(), 2)

    def test_complaint_of_an_accepted_guest_hides_the_host_at_once(self):
        self.ask()
        report = reverse("hosting:report", args=[StayRequest.objects.get().pk])
        self.client.post(report, {"text": "Ещё не был"})
        self.host.refresh_from_db()
        self.assertEqual(self.host.moderation_status, "published")
        self.ask()
        self.answer()
        report = reverse("hosting:report", args=[StayRequest.objects.latest("pk").pk])
        self.client.force_login(self.guest)
        self.client.post(report, {"text": "Просит залог"})
        self.host.refresh_from_db()
        self.assertEqual((self.host.moderation_status, StayReport.objects.count()), ("pending", 2))

    def test_complaint_closes_contacts_and_future_visits(self):
        self.ask()
        self.answer()
        self.client.post(reverse("hosting:report", args=[StayRequest.objects.get().pk]), {"text": "Передумала, пишет странное"})
        self.assertEqual(StayRequest.objects.get().status, "cancelled")
        self.assertEqual(mail.outbox[-1].to, ["guest@example.com"])
        StayRequest.objects.update(status="accepted")
        self.assertNotContains(self.see(self.guest), "улица Тайная")
        self.assertNotContains(self.see(self.owner), "+992900000022")

    def test_guest_of_today_cannot_be_accepted_after_a_complaint(self):
        self.ask(arrive=timezone.localdate())
        self.client.force_login(self.owner)
        self.client.post(reverse("hosting:report", args=[StayRequest.objects.get().pk]), {"text": "Грубит"})
        self.assertEqual(StayRequest.objects.get().status, "cancelled")
        StayRequest.objects.update(status="new")
        self.answer()
        self.assertEqual(StayRequest.objects.get().status, "new")

    def test_host_can_close_the_door_to_a_guest(self):
        self.ask()
        self.client.force_login(self.owner)
        self.client.post(reverse("hosting:report", args=[StayRequest.objects.get().pk]), {"text": "Грубит"})
        self.assertEqual(self.see(self.guest, self.host.get_absolute_url()).status_code, 404)
        self.assertNotContains(self.client.get(reverse("hosting:list")), "Нигора")

    def test_account_deletion_warns_people(self):
        self.ask()
        self.answer()
        delete_account(self.owner, lambda name, language: "https://example.com")
        self.assertEqual(mail.outbox[-1].to, ["guest@example.com"])
        self.assertFalse(Host.objects.exists() or StayRequest.objects.exists())


class HostFormTests(HostingTestCase):
    def test_new_profile_waits_for_a_moderator_and_edits_return_it(self):
        self.client.force_login(self.guest)
        url = reverse("hosting:edit")
        data = {
            "name": "Анна", "city": self.host.city_id, "household": "woman", "offers": ["meal"], "guests_max": 1, "languages": "Русский",
            "about": ABOUT, "address": "Дом 1", "contact": "+992900000022",
        }
        self.client.post(url, data)
        self.assertFalse(Host.objects.filter(owner=self.guest).exists())
        self.client.post(url, {**data, "adult": "on", "free": "on", "moderation_status": "published"})
        host = Host.objects.get(owner=self.guest)
        self.assertEqual(host.moderation_status, "pending")
        Host.objects.update(moderation_status="published")
        self.client.post(url, {**data, "guests_max": 3})
        host.refresh_from_db()
        self.assertEqual((host.guests_max, host.moderation_status), (3, "published"))
        self.client.post(url, {**data, "address": "Дом 2"})
        host.refresh_from_db()
        self.assertEqual(host.moderation_status, "pending")
        self.client.post(reverse("hosting:toggle"))
        host.refresh_from_db()
        self.assertFalse(host.is_open)

    def test_examples_never_reach_the_real_site(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo_hosts", stdout=StringIO())
        with override_settings(DEBUG=True):
            call_command("seed_demo_hosts", stdout=StringIO())
            self.assertContains(self.see(self.guest, reverse("hosting:list")), "Мавзуна")
            demo = Host.objects.filter(is_demo=True).first()
            self.client.post(demo.get_absolute_url(), self.data())
            self.assertFalse(StayRequest.objects.exists())
        self.assertNotContains(self.client.get(reverse("hosting:list")), "Мавзуна")
        call_command("seed_demo_hosts", clear=True, stdout=StringIO())
        self.assertEqual(Host.objects.count(), 1)
