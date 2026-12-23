from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from kuhiston.testing import make_place
from users.models import User

from .models import BookingCategory, BookingObject, BookingRequest


class BookingTests(TestCase):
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
