"""Два подтверждения в одну секунду. SQLite пишет по очереди, поэтому проверяем на PostgreSQL."""

from datetime import timedelta
from threading import Barrier, Thread

from django.db import connection
from django.test import Client, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from places.models import City, Country
from users.models import User

from .models import Agency, Tour, TourRequest


@skipUnlessDBFeature("has_select_for_update")
class SeatRaceTests(TransactionTestCase):
    def test_last_seats_are_sold_once(self):
        country = Country.objects.create(code="xx", name_ru="Страна", name_en="Land", name_tg="Кишвар", is_active=True)
        city = City.objects.create(country=country, code="xx-city", name_ru="Город", name_en="City", name_tg="Шаҳр", latitude=1, longitude=1)
        agent = User.objects.create_user("agent", password="x", business=True)
        agency = Agency.objects.create(owner=agent, name="Фирма", city=city, moderation_status="published")
        tour = Tour.objects.create(agency=agency, name_ru="Тур", days=1, price=1, group_max=5, moderation_status="published")
        day = timezone.localdate() + timedelta(days=9)
        requests = [
            TourRequest.objects.create(tour=tour, tourist_name=str(n), tourist_contact="@tourist", people=3, start_date=day) for n in range(4)
        ]
        start = Barrier(len(requests))

        def confirm(pk):
            client = Client()
            client.force_login(agent)
            start.wait()
            client.post(reverse("tours:answer", args=[pk, "confirm"]))
            connection.close()

        threads = [Thread(target=confirm, args=[request_obj.pk]) for request_obj in requests]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(TourRequest.objects.filter(status="confirmed").count(), 1)
