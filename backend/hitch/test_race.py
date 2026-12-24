"""Одновременные шаги двух людей. SQLite пишет по очереди, поэтому проверяем на PostgreSQL."""

from datetime import timedelta
from threading import Barrier, Thread

from django.db import connection
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from chat import service as chat
from chat.models import Conversation, Message
from places.models import City, Country
from users.models import User

from . import service
from .models import Driver, HitchMatch, HitchPost


def together(*steps):
    """Запускает шаги в один миг и возвращает ошибки, кроме обычных отказов."""
    start, errors = Barrier(len(steps)), []

    def run(step):
        start.wait()
        try:
            step()
        except chat.Refused:
            pass
        except Exception as error:
            errors.append(error)
        finally:
            connection.close()

    threads = [Thread(target=run, args=[step]) for step in steps]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return errors


@skipUnlessDBFeature("has_select_for_update")
class TogetherTests(TransactionTestCase):
    def setUp(self):
        country = Country.objects.create(code="xx", name_ru="Страна", name_en="Land", name_tg="Кишвар", is_active=True)
        self.cities = [
            City.objects.create(country=country, code=f"xx-{n}", name_ru=f"Г{n}", name_en=f"C{n}", name_tg=f"Ш{n}", latitude=n, longitude=1)
            for n in (1, 2)
        ]
        self.people = [User.objects.create_user(f"u{n}", password="x") for n in range(4)]

    def test_first_messages_to_each_other(self):
        one, two = self.people[:2]
        for _round in range(5):
            Conversation.objects.all().delete()
            errors = together(lambda: chat.start(one, two, "place", "Привет"), lambda: chat.start(two, one, "place", "Привет"))
            self.assertEqual(errors, [])
            self.assertEqual((Conversation.objects.count(), Message.objects.count()), (1, 2))

    def test_point_does_not_survive_the_block(self):
        one, two = self.people[:2]
        talk = chat.connect(one, two, "place")
        errors = together(*[lambda: chat.send(talk, one, point=(39, 68))] * 3, lambda: chat.block(one, two))
        self.assertEqual(errors, [])
        self.assertFalse(Message.objects.filter(latitude__isnull=False).exists())

    def test_last_seat_is_taken_once(self):
        driver, *passengers = self.people
        Driver.objects.create(user=driver, car="Нива", plate="01AA01", phone="1")
        post = HitchPost.objects.create(
            author=driver, kind="offer", start_city=self.cities[0], finish_city=self.cities[1],
            day=timezone.localdate() + timedelta(days=1), part="any", people=1,
        )
        matches = [service.propose(person, post, 1) for person in passengers]
        errors = together(*[lambda pk=match.pk: service.accept(driver, pk) for match in matches])
        self.assertEqual(errors, [])
        self.assertEqual(HitchMatch.objects.filter(status="agreed").count(), 1)
