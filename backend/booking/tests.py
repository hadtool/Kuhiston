from datetime import timedelta
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from kuhiston.testing import make_place
from places.models import Country
from users.models import User

from .account import delete_account
from .models import BookingCategory, BookingObject, BookingRequest, GuestReview


class BookingTestCase(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("owner", password="x", role=User.Role.PLACE_OWNER)
        self.tourist = User.objects.create_user("tourist", password="x")
        self.place = make_place()
        category = BookingCategory.objects.create(code="stay", name_ru="Жильё", name_en="Stay", name_tg="Манзил")
        self.object = BookingObject.objects.create(
            name_ru="Дом", name_en="House", name_tg="Хона", category=category, region=self.place.region,
            owner=self.owner, latitude=38.5, longitude=68.8,
        )
        self.object.places.add(self.place)
        self.url = reverse("booking:object_detail", args=[self.object.pk])
        self.data = {"tourist_name": "Гость", "tourist_contact": "guest@example.com"}

    def request(self, **extra):
        return BookingRequest.objects.create(booking_object=self.object, tourist=self.tourist, **self.data, **extra)


class BookingTests(BookingTestCase):
    def test_request_requires_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        response = self.client.post(self.url, self.data)
        self.assertRedirects(response, f"{reverse('users:login')}?next={self.url}")
        self.assertFalse(BookingRequest.objects.exists())

    def test_tourist_sends_and_cancels(self):
        self.client.force_login(self.tourist)
        self.client.post(self.url, self.data)
        request = BookingRequest.objects.get()
        self.assertEqual(request.tourist, self.tourist)
        self.assertContains(self.client.get(reverse("booking:my_requests")), "Дом")
        self.client.post(reverse("booking:cancel_request", args=[request.pk]))
        request.refresh_from_db()
        self.assertEqual(request.status, "cancelled")

    def test_dates_are_checked(self):
        self.client.force_login(self.tourist)
        today = timezone.localdate()
        for check_in, check_out in [(today - timedelta(1), today), (today + timedelta(3), today + timedelta(1))]:
            self.client.post(self.url, {**self.data, "check_in": check_in, "check_out": check_out})
        self.assertFalse(BookingRequest.objects.exists())

    def test_checkout_needs_checkin(self):
        self.client.force_login(self.tourist)
        self.client.post(self.url, {**self.data, "check_out": timezone.localdate() + timedelta(2)})
        self.assertFalse(BookingRequest.objects.exists())

    def test_contact_must_be_reachable(self):
        self.client.force_login(self.tourist)
        for bad in ("позвоните мне", "12", "guest@", "@ab"):
            self.client.post(self.url, {**self.data, "tourist_contact": bad})
        self.assertFalse(BookingRequest.objects.exists())
        for good in ("+49 (151) 000-00-00", "a@example.com", "@traveller"):
            self.client.post(self.url, {**self.data, "tourist_contact": good})
        self.assertEqual(BookingRequest.objects.count(), 3)

    def test_same_request_sent_twice_is_one_request(self):
        self.client.force_login(self.tourist)
        self.client.post(self.url, self.data)
        self.assertRedirects(self.client.post(self.url, self.data), reverse("booking:my_requests"))
        self.assertEqual(BookingRequest.objects.count(), 1)
        self.client.post(self.url, {**self.data, "notes": "Нас трое"})
        self.assertEqual(BookingRequest.objects.count(), 2)

    def test_tourist_gets_the_answer_in_their_language(self):
        self.addCleanup(translation.deactivate)
        self.object.phone = "+992 900 00 00 00"
        self.object.save()
        self.client.force_login(self.tourist)
        self.client.post("/en" + self.url, self.data)
        self.client.force_login(self.owner)
        self.client.post(reverse("booking:set_status", args=[BookingRequest.objects.get().pk, "confirmed"]))
        letter = mail.outbox[-1]
        self.assertEqual(letter.to, ["guest@example.com"])
        for text in ("House", "confirmed your request", "+992 900", "/en/booking/"):
            self.assertIn(text, letter.body)

    def test_owner_learns_about_cancellation_in_their_language(self):
        self.addCleanup(translation.deactivate)
        self.object.email = "host@example.com"
        self.object.save()
        request = self.request(status="confirmed")
        self.client.force_login(self.tourist)
        self.client.post(f"/en/booking/mine/{request.pk}/cancel/")
        self.assertEqual(mail.outbox[-1].to, ["host@example.com"])
        self.assertIn("отменил", mail.outbox[-1].subject)
        self.assertIn("http://testserver/booking/my/", mail.outbox[-1].body)

    def test_silent_owner_can_be_reminded_once(self):
        self.object.email = "host@example.com"
        self.object.save()
        request = self.request()
        url = reverse("booking:remind_owner", args=[request.pk])
        self.client.force_login(self.tourist)
        self.client.post(url)
        self.assertEqual(mail.outbox, [])  # сутки ещё не прошли
        BookingRequest.objects.update(created_at=timezone.now() - timedelta(days=2))
        self.assertContains(self.client.get(reverse("booking:my_requests")), url)
        self.client.post(url)
        self.client.post(url)
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotContains(self.client.get(reverse("booking:my_requests")), url)

    def test_failed_reminder_can_be_repeated(self):
        self.object.email = "host@example.com"
        self.object.save()
        self.request()
        BookingRequest.objects.update(created_at=timezone.now() - timedelta(days=2))
        self.client.force_login(self.tourist)
        url = reverse("booking:remind_owner", args=[BookingRequest.objects.get().pk])
        with mock.patch("booking.notify.send_mail", side_effect=OSError), self.assertLogs("booking.notify", "ERROR"):
            self.assertContains(self.client.post(url, follow=True), "отправить не удалось")
        self.client.post(url)
        self.assertEqual(len(mail.outbox), 1)

    def test_rejected_guest_sees_similar_offers_and_keeps_the_plan(self):
        def another(name, lat, owner=None, **extra):
            return BookingObject.objects.create(**{
                "name_ru": name, "category": self.object.category, "region": self.object.region, "owner": owner,
                "latitude": lat, "longitude": 68.8, **extra,
            })
        another("Соседний дом", 38.6)
        another("Второй дом того же хозяина", 38.6, self.owner)
        another("Слишком далеко", 41)
        another("Скрытый", 38.6, is_active=False)
        self.client.force_login(self.tourist)
        page = lambda: self.client.get(reverse("booking:my_requests"))  # noqa: E731
        request = self.request(notes="Хочу поехать по этому плану: http://testserver/plan/?days=3&fixed=1,2")
        self.assertNotContains(page(), "Соседний дом")
        request.change_status("rejected", allowed_from=["new"])
        self.assertContains(page(), "Соседний дом")
        self.assertContains(page(), "?plan=days%3D3%26fixed%3D1%2C2")
        for name in ("Второй дом того же", "Слишком далеко", "Скрытый"):
            self.assertNotContains(page(), name)

    def test_date_far_in_the_future_is_rejected(self):
        self.client.force_login(self.tourist)
        self.assertContains(self.client.post(self.url, {**self.data, "check_in": "9999-12-31"}), "ближайшие два года")
        self.assertFalse(BookingRequest.objects.exists())

    def test_past_trip_cannot_be_cancelled(self):
        self.client.force_login(self.tourist)
        for days, status in ((-1, "confirmed"), (0, "cancelled")):
            BookingRequest.objects.all().delete()
            request = BookingRequest.objects.create(
                booking_object=self.object, tourist=self.tourist, tourist_name="Анна", tourist_contact="@anna_t",
                status="confirmed", check_in=timezone.localdate() + timedelta(days=days),
            )
            self.client.post(reverse("booking:cancel_request", args=[request.pk]))
            request.refresh_from_db()
            self.assertEqual(request.status, status)

    def test_trip_with_a_review_cannot_be_cancelled(self):
        request = BookingRequest.objects.create(
            booking_object=self.object, tourist=self.tourist, tourist_name="Анна", tourist_contact="@anna_t",
            status="confirmed", check_in=timezone.localdate(),
        )
        GuestReview.objects.create(request=request, rating=2, text="Не понравилось")
        self.client.force_login(self.tourist)
        self.client.post(reverse("booking:cancel_request", args=[request.pk]))
        request.refresh_from_db()
        self.assertEqual(request.status, "confirmed")

    def test_editing_a_listing_keeps_qr_visits(self):
        opened = BookingObject.objects.get(pk=self.object.pk)
        self.client.get(reverse("short_link", args=[self.object.pk]))
        opened.name_ru = "Новое имя"
        opened.save()
        opened.refresh_from_db()
        self.assertEqual((opened.name_ru, opened.qr_visits), ("Новое имя", 1))

    def test_deleting_an_account_erases_contacts_but_not_other_people(self):
        self.object.email = "host@example.com"
        self.object.save()
        self.tourist.set_password("tourist-pass-1")
        self.tourist.save()
        request = self.request(notes="Мой адрес: Рудаки 1")
        self.client.force_login(self.tourist)
        url = reverse("users:delete")
        self.client.post(url, {"password": "guess"})
        self.assertTrue(User.objects.filter(pk=self.tourist.pk).exists())
        self.client.post(url, {"password": "tourist-pass-1"})
        self.assertFalse(User.objects.filter(username="tourist").exists())
        request.refresh_from_db()
        self.assertEqual((request.status, request.tourist_contact, request.notes), ("cancelled", "—", ""))
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("Рудаки", mail.outbox[0].body)
        self.assertNotIn(self.data["tourist_contact"], mail.outbox[0].body)
        self.assertTrue(BookingObject.objects.get().is_active)

    def test_review_survives_the_deleted_account(self):
        request = BookingRequest.objects.create(
            booking_object=self.object, tourist=self.tourist, tourist_name="Анна", tourist_contact="@anna_t",
            status="confirmed", check_in=timezone.localdate(),
        )
        GuestReview.objects.create(request=request, rating=5, text="Тепло и вкусно")
        delete_account(self.tourist, lambda name, language: "")
        page = self.client.get(self.url)
        self.assertContains(page, "Тепло и вкусно")
        self.assertNotContains(page, "Анна")

    def test_deleting_an_owner_hides_listings_and_answers_guests(self):
        self.tourist.email = "guest@example.com"
        self.tourist.save()
        self.owner.set_password("owner-pass-1")
        self.owner.save()
        self.object.phone = "+992900112233"
        self.object.save()
        request = self.request()
        self.client.force_login(self.owner)
        self.client.post(reverse("users:delete"), {"password": "owner-pass-1"})
        self.object.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual((self.object.is_active, self.object.phone, request.status), (False, "", "rejected"))
        self.assertEqual(mail.outbox[0].to, ["guest@example.com"])

    def test_owner_is_warned_about_overlapping_dates(self):
        day = timezone.localdate() + timedelta(days=10)
        stay = lambda start, end, **extra: BookingRequest.objects.create(  # noqa: E731
            booking_object=self.object, tourist=self.tourist, tourist_name="Гость", tourist_contact="@guest",
            check_in=day + timedelta(days=start), check_out=end and day + timedelta(days=end), **extra,
        )
        stay(0, 3, status="confirmed")
        self.client.force_login(self.owner)
        warning = "уже подтвердили другую"
        next_guest = stay(3, 5)
        self.assertNotContains(self.client.get(reverse("booking:my_panel")), warning)  # заезд в день выезда
        next_guest.delete()
        stay(2, None)
        self.assertContains(self.client.get(reverse("booking:my_panel")), warning, count=1)

    def test_calendar_file_is_only_for_the_two_sides(self):
        day = timezone.localdate() + timedelta(days=10)
        request = BookingRequest.objects.create(
            booking_object=self.object, tourist=self.tourist, tourist_name="Анна; X", tourist_contact="@anna_t",
            check_in=day, notes="Очень длинный комментарий, " * 10 + "\nEND:VEVENT",
        )
        url = reverse("booking:request_calendar", args=[request.pk])
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 404)  # ещё не подтверждена
        request.change_status("confirmed", allowed_from=["new"])
        text = self.client.get(url).content.decode()
        self.assertIn(f"DTSTART;VALUE=DATE:{day:%Y%m%d}\r\nDTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}", text)
        self.assertIn("SUMMARY:Анна\\; X", text)
        self.assertEqual(text.split("\r\n").count("END:VEVENT"), 1)
        self.assertLessEqual(max(len(line.encode()) for line in text.split("\r\n")), 75)
        self.client.force_login(self.tourist)
        self.assertNotContains(self.client.get(url), "anna_t")
        self.client.force_login(User.objects.create_user("stranger", password="x"))
        self.assertEqual(self.client.get(url).status_code, 404)

    @override_settings(SITE_DOMAIN="kuh.example")
    def test_poster_leads_guests_to_the_listing_in_their_language(self):
        poster = reverse("booking:poster", args=[self.object.pk])
        self.client.force_login(self.tourist)
        self.assertEqual(self.client.get(poster).status_code, 404)
        self.client.force_login(self.owner)
        page = self.client.get(poster)
        self.assertContains(page, f"http://kuh.example/b/{self.object.pk}/")
        self.assertContains(page, "<svg")
        self.client.logout()
        link = f"/b/{self.object.pk}/"
        english = self.client.get(link, headers={"accept-language": "en-GB,en;q=0.9"})
        self.assertRedirects(english, f"/en/booking/object/{self.object.pk}/")
        self.client.cookies.clear()
        self.assertRedirects(self.client.get(link, headers={"accept-language": "de"}), self.url)
        self.object.refresh_from_db()
        self.assertEqual(self.object.qr_visits, 2)
        BookingObject.objects.update(is_active=False)
        self.assertRedirects(self.client.get(link), reverse("booking:object_list"))

    def test_late_answer_does_not_overwrite_a_cancellation(self):
        request = self.request()
        stale = BookingRequest.objects.get(pk=request.pk)  # владелец открыл страницу до отмены
        self.assertTrue(request.change_status("cancelled", allowed_from=["new"]))
        self.assertFalse(stale.change_status("confirmed", allowed_from=["new"]))
        self.assertEqual(stale.status, "cancelled")

    def test_only_owner_changes_status_and_only_by_post(self):
        request = self.request()
        url = reverse("booking:set_status", args=[request.pk, "confirmed"])
        self.client.force_login(self.tourist)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        request.refresh_from_db()
        self.assertEqual(request.status, "confirmed")

    def test_cancelled_request_cannot_be_confirmed(self):
        request = self.request(status="cancelled")
        self.client.force_login(self.owner)
        self.client.post(reverse("booking:set_status", args=[request.pk, "confirmed"]))
        request.refresh_from_db()
        self.assertEqual(request.status, "cancelled")

    def test_stranger_cannot_cancel(self):
        request = self.request()
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reverse("booking:cancel_request", args=[request.pk])).status_code, 404)

    def test_filter_by_place(self):
        url = reverse("booking:object_list")
        self.assertContains(self.client.get(url, {"place": self.place.pk}), "Дом")
        for bad in ["abc", "999999", "²"]:
            response = self.client.get(url, {"place": bad})
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, "Дом")


    def test_filter_by_region_keeps_the_category(self):
        far = make_place("Хорог", 37.49, 71.55, region="gbao")
        BookingObject.objects.create(
            name_ru="Памирский дом", name_en="Pamir home", name_tg="Хонаи помирӣ", category=self.object.category,
            region=far.region, latitude=37.49, longitude=71.55,
        )
        page = self.client.get(reverse("booking:object_list"), {"region": "gbao", "category": "stay"})
        self.assertContains(page, "Памирский дом")
        self.assertNotContains(page, "<h3>Дом</h3>")
        self.assertContains(page, "?category=stay&amp;region=gbao")
        self.assertContains(self.client.get(reverse("booking:object_list"), {"region": "nowhere"}), "<h3>Дом</h3>")


class GuestReviewTests(BookingTestCase):
    def review(self, request, **data):
        return self.client.post(reverse("booking:review_add", args=[request.pk]), {"rating": 5, "text": "Тепло и вкусно", **data})

    def test_only_a_guest_who_really_went_can_review(self):
        today = timezone.localdate()
        self.client.force_login(self.tourist)
        for extra in ({"status": "new"}, {"status": "rejected", "check_in": today}, {"status": "confirmed", "check_in": today + timedelta(1)},
                      {"status": "confirmed"}, {"status": "cancelled", "check_in": today}):
            with self.subTest(extra):
                self.review(self.request(**extra))
        self.assertFalse(GuestReview.objects.exists())
        done = self.request(status="confirmed", check_in=today - timedelta(3))
        self.review(done)
        self.review(done, rating=1)
        self.assertEqual(GuestReview.objects.get().rating, 5)
        page = self.client.get(self.url)
        self.assertContains(page, "Тепло и вкусно")
        self.assertEqual((page.context["object"].rating, page.context["object"].reviews_count), (5, 1))
        BookingRequest.objects.filter(pk=done.pk).update(status="cancelled")
        self.assertNotContains(self.client.get(self.url), "Тепло и вкусно")
        BookingRequest.objects.filter(pk=done.pk).update(status="confirmed")
        GuestReview.objects.update(is_hidden=True)
        page = self.client.get(self.url)
        self.assertNotContains(page, "Тепло и вкусно")
        self.assertEqual(page.context["object"].reviews_count, 0)

    def test_nobody_reviews_themselves_or_for_others(self):
        today = timezone.localdate()
        own = BookingRequest.objects.create(booking_object=self.object, tourist=self.owner, status="confirmed", check_in=today, **self.data)
        self.client.force_login(self.owner)
        self.review(own)
        self.assertEqual(self.review(self.request(status="confirmed", check_in=today)).status_code, 404)
        self.assertFalse(GuestReview.objects.exists())


class OwnerListingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("host", password="x")
        self.near = make_place("Рядом", 38.5, 68.8)
        self.far = make_place("Далеко", 40.2, 69.6, region="khatlon")
        self.url = reverse("booking:object_add")
        self.data = {
            "category": BookingCategory.objects.get(code="guest_house").pk, "name": "Дом у реки",
            "description": "Две комнаты, ужин", "price_from": "150", "price_unit": "person_night",
            "phone": "+992 900 00 00 00", "has_whatsapp": "on", "latitude": "38.51", "longitude": "68.81",
        }

    def add(self, **extra):
        self.client.force_login(self.user)
        return self.client.post(self.url, {**self.data, **extra})

    def test_guest_sees_terms_and_must_log_in(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertRedirects(self.client.post(self.url, self.data), f"{reverse('users:login')}?next={self.url}")

    def test_form_offers_a_map_instead_of_typing_coordinates(self):
        self.client.force_login(self.user)
        page = self.client.get(self.url)
        self.assertContains(page, 'id="point-picker"')
        self.assertContains(page, 'value="38.559800,68.787000"')  # Душанбе в списке городов

    def test_listing_waits_for_moderation(self):
        self.assertRedirects(self.add(), reverse("booking:my_panel"))
        obj = BookingObject.objects.get()
        self.assertEqual((obj.owner, obj.region, list(obj.places.all())), (self.user, self.near.region, [self.near]))
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_place_owner())
        self.assertEqual(self.client.get(obj.get_absolute_url()).status_code, 404)
        self.assertNotContains(self.client.get(reverse("booking:object_list")), "Дом у реки")
        BookingObject.objects.update(moderation_status="published")
        page = self.client.get(obj.get_absolute_url())
        self.assertContains(page, "https://wa.me/992900000000")
        self.assertContains(page, "150")

    def test_name_in_another_language_is_shown_everywhere(self):
        self.client.force_login(self.user)
        self.client.post("/en" + self.url, {**self.data, "name": "River house"})
        self.addCleanup(translation.deactivate)
        obj = BookingObject.objects.get()
        self.assertEqual([obj.get_name(code) for code in ("ru", "en", "tg")], ["River house"] * 3)
        self.client.post(f"/en/booking/object/{obj.pk}/edit/", {**self.data, "name": "Lake house"})
        obj.refresh_from_db()
        self.assertEqual([obj.get_name(code) for code in ("ru", "en", "tg")], ["Lake house"] * 3)

    def test_price_change_stays_online_but_new_text_is_checked(self):
        self.add()
        obj = BookingObject.objects.get()
        BookingObject.objects.update(moderation_status="published")
        edit = reverse("booking:object_edit", args=[obj.pk])
        self.client.post(edit, {**self.data, "price_from": "200"})
        obj.refresh_from_db()
        self.assertEqual((obj.price_from, obj.moderation_status), (200, "published"))
        self.client.post(edit, {**self.data, "name": "Другое"})
        obj.refresh_from_db()
        self.assertEqual((obj.name_ru, obj.moderation_status), ("Другое", "pending"))

    def test_bad_input_is_explained(self):
        for extra in ({"latitude": "0", "longitude": "0"}, {"phone": "12"}, {"price_unit": ""}, {"price_from": "-5"}):
            with self.subTest(extra):
                self.assertEqual(self.add(**extra).status_code, 200)
        self.assertFalse(BookingObject.objects.exists())

    def test_rejected_listings_do_not_block_new_ones(self):
        for _ in range(10):
            self.add()
        self.add(name="Одиннадцатое")
        self.assertEqual(BookingObject.objects.count(), 10)
        BookingObject.objects.update(moderation_status="rejected")
        self.add(name="Одиннадцатое")
        self.assertEqual(BookingObject.objects.count(), 11)

    def test_owner_near_the_border_chooses_the_country(self):
        Country.objects.create(
            code="uz", name_ru="Узбекистан", name_en="Uzbekistan", name_tg="Ӯзбекистон", currency_ru="сум", currency_en="UZS",
            currency_tg="сӯм", emergency_phone="112", ambulance_phone="103", police_phone="102", fire_phone="101",
            phone_prefix="+998", is_active=True,
        )
        across = make_place("За границей", 38.9, 68.8, region="uz-x", country="uz")
        tajikistan = self.near.region.country
        self.assertContains(self.client.get(self.url), "Зарегистрироваться")
        self.add(phone="900000000")
        self.assertFalse(BookingObject.objects.exists())  # страна не выбрана
        self.add(phone="900000000", country=across.region.country.pk)
        self.add(phone="900000000", country=tajikistan.pk)
        self.assertEqual(
            [(o.region, o.phone[:4]) for o in BookingObject.objects.order_by("pk")],
            [(across.region, "+998"), (self.near.region, "+992")],
        )

    def test_strangers_cannot_edit_or_hide(self):
        self.add()
        obj = BookingObject.objects.get()
        self.client.force_login(User.objects.create_user("other", password="x"))
        self.assertEqual(self.client.get(reverse("booking:object_edit", args=[obj.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("booking:object_toggle", args=[obj.pk])).status_code, 404)

    def test_owner_is_notified_and_mail_failure_does_not_lose_the_request(self):
        self.add(email="host@example.com")
        BookingObject.objects.update(moderation_status="published")
        url = BookingObject.objects.get().get_absolute_url()
        guest = {"tourist_name": "Гость", "tourist_contact": "+49 151 0000000"}
        self.client.post(url, guest)
        self.assertEqual(mail.outbox[0].to, ["host@example.com"])
        self.assertIn("+49 151 0000000", mail.outbox[0].body)
        with mock.patch("booking.notify.send_mail", side_effect=OSError), self.assertLogs("booking.notify", "ERROR"):
            self.client.post(url, {**guest, "notes": "Ещё вопрос"})
        self.assertEqual(BookingRequest.objects.count(), 2)
        self.assertContains(self.client.get(reverse("booking:my_panel")), "https://wa.me/491510000000")
