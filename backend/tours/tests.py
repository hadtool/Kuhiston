import re
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone, translation

from booking.account import delete_account
from kuhiston.testing import LanguageTestCase, make_place
from places.models import City
from users.models import User

from .models import Agency, Tour, TourRequest


class TourTestCase(LanguageTestCase):
    def setUp(self):
        super().setUp()
        self.agent = User.objects.create_user("agent", "agent@example.com", "x", business=True)
        self.tourist = User.objects.create_user("tourist", "tourist@example.com", "x")
        self.agency = Agency.objects.create(
            owner=self.agent, name="Фирма", city=City.objects.get(code="dushanbe"), phone="+992900000001", moderation_status="published",
        )
        self.tour = Tour.objects.create(
            agency=self.agency, name_ru="Тур к озеру", description_ru="День 1", included_ru="Гид", days=2, price=100,
            currency="USD", group_max=5, moderation_status="published",
        )
        self.day = timezone.localdate() + timedelta(days=20)
        self.departure = self.tour.departures.create(start_date=self.day, seats=3)

    def ask(self, people=2, **extra):
        self.client.force_login(self.tourist)
        return self.client.post(self.tour.get_absolute_url(), {
            "departure": self.departure.pk, "people": people, "tourist_name": "Анна", "tourist_contact": "+992900000002", **extra,
        })

    def answer(self, request_obj, answer="confirm"):
        self.client.force_login(self.agent)
        return self.client.post(reverse("tours:answer", args=[request_obj.pk, answer]))


class TourPagesTests(TourTestCase):
    def test_only_checked_tours_of_checked_agencies_are_public(self):
        pages = [reverse("tours:list"), self.agency.get_absolute_url(), self.tour.get_absolute_url()]
        for url in pages:
            self.assertContains(self.client.get(url), "Тур к озеру")
        for obj in (self.tour, self.agency):
            type(obj).objects.filter(pk=obj.pk).update(moderation_status="pending")
            self.assertNotContains(self.client.get(pages[0]), "Тур к озеру")
            self.assertEqual(self.client.get(pages[2]).status_code, 404)
            type(obj).objects.filter(pk=obj.pk).update(moderation_status="published")

    def test_place_leads_to_its_tours(self):
        place = make_place()
        self.assertNotContains(self.client.get(place.get_absolute_url()), "/tours/?place=")
        self.tour.places.add(place)
        self.assertContains(self.client.get(place.get_absolute_url()), f"{reverse('tours:list')}?place={place.pk}")
        self.assertContains(self.client.get(reverse("tours:list"), {"place": place.pk, "days": "2-4"}), "Тур к озеру")
        for query in ({"days": "10"}, {"place": place.pk, "days": "1"}):
            self.assertNotContains(self.client.get(reverse("tours:list"), query), "Тур к озеру")
        self.assertEqual(self.client.get(reverse("tours:list"), {"place": "²", "days": "x"}).status_code, 200)


class TourRequestTests(TourTestCase):
    def test_request_is_answered_and_seats_are_not_sold_twice(self):
        self.assertRedirects(self.ask(), reverse("booking:my_requests"))
        self.assertEqual(mail.outbox[0].to, ["agent@example.com"])
        self.ask(tourist_name="Борис")
        first, second = TourRequest.objects.order_by("pk")
        self.assertEqual(first.start_date, self.day)
        self.answer(first)
        self.answer(second)
        first.refresh_from_db(), second.refresh_from_db()
        self.assertEqual((first.status, second.status), ("confirmed", "new"))
        self.assertEqual(mail.outbox[-1].to, ["tourist@example.com"])
        self.assertContains(self.ask(people=2), "Свободно: 1")
        self.assertContains(self.client.get(reverse("booking:my_requests")), "+992900000001")

    def test_double_click_sends_one_request(self):
        self.ask()
        self.ask()
        self.assertEqual(TourRequest.objects.count(), 1)

    def test_daily_limit(self):
        with mock.patch("tours.views.REQUESTS_PER_DAY", 1):
            self.ask()
            self.ask(tourist_name="Ещё раз")
        self.assertEqual(TourRequest.objects.count(), 1)

    def test_own_date_and_group_size(self):
        self.ask(departure="", start_date=self.day + timedelta(days=5), people=5)
        self.assertEqual(TourRequest.objects.get().start_date, self.day + timedelta(days=5))
        self.ask(departure="", people=6)
        self.ask(departure="", start_date=timezone.localdate() - timedelta(days=1))
        self.assertEqual(TourRequest.objects.count(), 1)

    def test_own_date_on_a_departure_day_takes_the_same_seats(self):
        self.ask(departure="", start_date=self.day, people=3)
        request_obj = TourRequest.objects.get()
        self.assertEqual(request_obj.departure, self.departure)
        self.answer(request_obj)
        self.assertContains(self.ask(departure="", start_date=self.day, people=1), "Свободно: 0")

    def test_group_limit_holds_without_a_departure(self):
        day = self.day + timedelta(days=7)
        for name in ("Анна", "Борис"):
            self.ask(departure="", start_date=day, people=4, tourist_name=name)
        for request_obj in TourRequest.objects.order_by("pk"):
            self.answer(request_obj)
        self.assertEqual(TourRequest.objects.filter(status="confirmed").count(), 1)

    def test_chosen_departure_is_not_lost_when_seats_run_out(self):
        self.ask(people=3)
        self.answer(TourRequest.objects.get())
        self.assertContains(self.ask(people=1), "мест уже нет")
        self.assertEqual(TourRequest.objects.count(), 1)

    def test_new_departure_counts_people_already_going_that_day(self):
        day = self.day + timedelta(days=3)
        self.ask(departure="", start_date=day, people=4)
        self.answer(TourRequest.objects.get())
        dates = reverse("tours:dates", args=[self.tour.pk])
        self.assertContains(self.client.post(dates, {"start_date": day, "seats": 3}), "уже подтверждено человек: 4")
        self.assertContains(self.client.post(dates, {"start_date": day, "seats": 6}), "не больше 5 человек")
        self.client.post(dates, {"start_date": day, "seats": 5})
        self.assertEqual(self.tour.departures.with_free_seats().get(start_date=day).free, 1)
        self.assertIsNotNone(TourRequest.objects.get().departure)

    def test_blocked_owner_gets_no_requests(self):
        User.objects.filter(pk=self.agent.pk).update(is_active=False)
        self.assertEqual(self.client.get(self.tour.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(self.agency.get_absolute_url()).status_code, 404)

    def test_strangers_cannot_answer_or_cancel(self):
        self.ask()
        request_obj = TourRequest.objects.get()
        self.assertEqual(self.client.post(reverse("tours:answer", args=[request_obj.pk, "confirm"])).status_code, 404)
        self.client.force_login(self.agent)
        self.assertEqual(self.client.post(reverse("tours:cancel", args=[request_obj.pk])).status_code, 404)
        self.client.force_login(self.tourist)
        self.client.post(reverse("tours:cancel", args=[request_obj.pk]))
        self.answer(request_obj)
        request_obj.refresh_from_db()
        self.assertEqual(request_obj.status, "cancelled")

    def test_guest_is_asked_to_log_in(self):
        response = self.client.post(self.tour.get_absolute_url(), {"people": 1})
        self.assertIn("/users/login/", response.url)

    def test_account_deletion_closes_requests(self):
        self.ask()
        delete_account(self.tourist, lambda name, language: "https://example.com")
        request_obj = TourRequest.objects.get()
        self.assertEqual((request_obj.status, request_obj.tourist_contact, request_obj.tourist), ("cancelled", "—", None))
        self.assertNotIn("+992900000002", mail.outbox[-1].body)
        TourRequest.objects.create(tour=self.tour, tourist_name="Гость", tourist_contact="guest@example.com")
        delete_account(self.agent, lambda name, language: "https://example.com")
        self.assertEqual(mail.outbox[-1].to, ["guest@example.com"])
        self.agency.refresh_from_db()
        self.assertEqual((self.agency.phone, self.agency.owner), ("", None))
        self.assertEqual(self.client.get(self.tour.get_absolute_url()).status_code, 404)


class AgencyCabinetTests(TourTestCase):
    def form(self, **extra):
        return {"name": "Новая фирма", "description": "Возим по горам", "city": self.agency.city_id, "phone": "+992 900 00 00 03", **extra}

    def tour_form(self, **extra):
        return {"name": "Three days", "description": "Day 1", "included": "Guide", "days": 3, "price": 50, "group_max": 4, **extra}

    def test_new_agency_and_tour_wait_for_moderation(self):
        self.client.force_login(self.tourist)
        self.assertRedirects(self.client.post(reverse("tours:agency_edit"), self.form(is_verified="on")), reverse("tours:cabinet"))
        agency = Agency.objects.get(owner=self.tourist)
        self.assertEqual((agency.moderation_status, agency.is_verified), ("pending", False))
        self.tourist.refresh_from_db()
        self.assertTrue(self.tourist.is_place_owner())
        self.client.post("/en" + reverse("tours:add"), self.tour_form(moderation_status="published"))
        translation.activate("ru")
        tour = agency.tours.get()
        self.assertEqual((tour.name_en, tour.name_ru, tour.moderation_status), ("Three days", "Three days", "pending"))
        self.assertRedirects(
            self.client.post(reverse("tours:dates", args=[tour.pk]), {"start_date": self.day, "seats": 4}),
            reverse("tours:dates", args=[tour.pk]),
        )
        self.assertContains(self.client.post(reverse("tours:dates", args=[tour.pk]), {"start_date": self.day, "seats": 4}), "Такая дата уже есть")
        self.assertContains(self.client.get(reverse("tours:cabinet")), "Three days")

    def test_price_changes_at_once_but_text_is_checked_again(self):
        self.client.force_login(self.agent)
        url = reverse("tours:edit", args=[self.tour.pk])
        same = self.tour_form(name="Тур к озеру", description="День 1", included="Гид", price=120)
        self.client.post(url, same)
        self.tour.refresh_from_db()
        self.assertEqual((self.tour.price, self.tour.moderation_status), (120, "published"))
        self.client.post(url, {**same, "description": "День 1 и ещё"})
        self.tour.refresh_from_db()
        self.assertEqual(self.tour.moderation_status, "pending")

    def test_renaming_removes_the_verified_mark(self):
        Agency.objects.filter(pk=self.agency.pk).update(is_verified=True)
        self.client.force_login(self.agent)
        self.client.post(reverse("tours:agency_edit"), self.form())
        self.agency.refresh_from_db()
        self.assertEqual((self.agency.is_verified, self.agency.moderation_status), (False, "pending"))
        Agency.objects.update(is_verified=True, moderation_status="published")
        self.client.post(reverse("tours:agency_edit"), self.form(phone="+992 900 00 00 04"))
        self.agency.refresh_from_db()
        self.assertEqual((self.agency.is_verified, self.agency.moderation_status), (False, "published"))

    def test_other_agencies_are_closed(self):
        Agency.objects.create(owner=self.tourist, name="Чужая", city=self.agency.city)
        self.client.force_login(self.tourist)
        for name, pk in [("edit", self.tour.pk), ("dates", self.tour.pk)]:
            self.assertEqual(self.client.get(reverse(f"tours:{name}", args=[pk])).status_code, 404)
        for name, pk in [("toggle", self.tour.pk), ("date_delete", self.departure.pk)]:
            self.assertEqual(self.client.post(reverse(f"tours:{name}", args=[pk])).status_code, 404)

    def test_date_with_confirmed_people_stays(self):
        self.ask()
        self.answer(TourRequest.objects.get())
        delete = reverse("tours:date_delete", args=[self.departure.pk])
        self.client.post(delete)
        self.assertEqual(self.tour.departures.count(), 1)
        TourRequest.objects.update(status="rejected")
        self.client.post(delete)
        self.assertEqual(self.tour.departures.count(), 0)


class DemoTests(LanguageTestCase):
    def seed(self, **options):
        call_command("seed_demo_tours", stdout=StringIO(), **options)

    def test_examples_never_reach_the_real_site(self):
        with self.assertRaises(CommandError):
            self.seed()
        with override_settings(DEBUG=True):
            self.seed()
            tour = Tour.objects.first()
            self.assertContains(self.client.get(reverse("tours:list")), "Пример")
            self.assertContains(self.client.get(tour.get_absolute_url()), "Это выдуманный пример")
            self.client.force_login(User.objects.create_user("t", password="x"))
            self.client.post(tour.get_absolute_url(), {"people": 1, "tourist_name": "А", "tourist_contact": "+992900000002"})
            self.assertFalse(TourRequest.objects.exists())
        self.assertNotContains(self.client.get(reverse("tours:list")), tour.name_ru)
        self.assertEqual(self.client.get(tour.get_absolute_url()).status_code, 404)
        self.assertFalse(re.search("/tours/\\d", self.client.get("/sitemap.xml").content.decode()))
        self.seed(clear=True)
        self.assertFalse(Agency.objects.exists())
