from datetime import timedelta

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from kuhiston.testing import LanguageTestCase, make_place
from users.models import User

from . import feed
from .models import Checkin, FamilyLink


class LiveTestCase(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.place = make_place("Озеро")
        long_ago = timezone.now() - timedelta(days=30)
        self.people = [User.objects.create_user(f"person{n}", password="x", date_joined=long_ago) for n in range(12)]

    def check_in(self, people, place=None, hours=4, **extra):
        for person in people:
            Checkin.objects.create(**{
                "user": person, "place": place or self.place, "is_public": True,
                "created_at": timezone.now() - timedelta(hours=hours), **extra,
            })

    def shown(self, later=0):
        data = feed.build(timezone.now() + timedelta(hours=later))
        return {p["names"]["ru"]: p["people"] for p in data["places"]}, {r["names"]["ru"]: r["people"] for r in data["regions"]}


class PublicMapTests(LiveTestCase):
    def test_fewer_than_five_people_are_never_shown(self):
        self.check_in(self.people[:4])
        self.check_in(self.people[:4])  # те же люди ещё раз: пятым человеком это не станет
        self.check_in(self.people[4:6], is_public=False)
        User.objects.filter(pk=self.people[6].pk).update(is_active=False)
        self.check_in(self.people[6:7])
        self.assertEqual(self.shown(), ({}, {}))
        self.check_in(self.people[7:8])
        self.assertEqual(self.shown(), ({"Озеро": "5+"}, {"sugd": "5+"}))

    def test_numbers_are_rounded_and_the_time_is_delayed(self):
        self.check_in(self.people[:9])
        self.check_in(self.people[9:], hours=0.9)
        self.assertEqual(self.shown()[0], {"Озеро": "5+"})
        self.assertEqual(self.shown(later=3)[0], {"Озеро": "10+"})
        self.assertEqual(self.shown(later=8), ({}, {}))

    def test_fresh_accounts_do_not_help_to_find_a_person(self):
        self.check_in(self.people[:1])
        self.check_in([User.objects.create_user(f"fake{n}") for n in range(6)])
        self.assertEqual(self.shown(), ({}, {}))

    def test_a_person_is_counted_only_in_the_last_place(self):
        other = make_place("Крепость")
        self.check_in(self.people[:5], hours=5)
        self.check_in(self.people[:1], place=other, hours=4)
        places, regions = self.shown()
        self.assertEqual((places, regions), ({}, {"sugd": "5+"}))

    def test_pamir_is_a_day_late_and_only_by_region_and_the_border_is_never_shown(self):
        murghab = make_place("Мургаб", 38.17, 73.97, region="gbao")
        border = make_place("Вахан", 37.04, 72.68, region="gbao")
        self.check_in(self.people[:5], place=murghab, hours=23)
        self.assertEqual(self.shown(), ({}, {}))
        Checkin.objects.all().delete()
        self.check_in(self.people[:5], place=murghab, hours=37)
        self.assertEqual(self.shown(), ({}, {"gbao": "5+"}))
        Checkin.objects.update(place=border)
        self.assertEqual(self.shown(), ({}, {}))

    def test_feed_is_cached_and_holds_nothing_personal(self):
        self.check_in(self.people[:5], latitude=38.123456, longitude=68.654321)
        response = self.client.get(reverse("api-live"))
        self.assertIn("s-maxage=300", response["Cache-Control"])
        self.assertNotIn("Cookie", response.get("Vary", ""))
        self.assertEqual(response.json()["places"][0]["people"], "5+")
        for secret in ("person0", "38.123", "68.654"):
            self.assertNotIn(secret, response.content.decode())
        with self.assertNumQueries(0):
            self.client.get(reverse("api-live"))

    def test_only_one_visitor_counts_after_a_restart(self):
        cache.add("live:turn", 1, 300)  # сводку уже считает другой запрос
        response = self.client.get(reverse("api-live"))
        self.assertEqual((response.json()["places"], response["Cache-Control"]), ([], "public, max-age=5, s-maxage=5"))

    def test_example_is_marked_and_only_for_development(self):
        self.assertNotIn("example", feed.current()[0])
        cache.clear()
        with override_settings(DEBUG=True):
            self.assertTrue(feed.current()[0]["example"])


class CheckinTests(LiveTestCase):
    def setUp(self):
        super().setUp()
        self.url, self.add = reverse("live:map"), reverse("live:checkin")
        self.client.force_login(self.people[0])

    def test_checkin_and_forget(self):
        self.assertContains(self.client.get(self.url, {"place": self.place.pk}), f'<option value="{self.place.pk}" selected')
        self.client.post(self.add, {"place": self.place.pk, "is_public": "on"})
        self.client.post(self.add, {"point": "38.55,68.77", "is_public": "on"})
        point, place = Checkin.objects.all()
        self.assertEqual((point.is_public, place.is_public, place.latitude), (False, True, None))
        for data in ({}, {"point": "nan,1"}, {"place": 99999}):
            self.client.post(self.add, data)
        self.assertEqual(Checkin.objects.count(), 2)
        self.client.post(reverse("live:forget"))
        self.assertFalse(Checkin.objects.exists())

    def test_guests_look_but_do_not_check_in(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertIn("/users/login/", self.client.post(self.add, {"place": self.place.pk}).url)

    def test_old_marks_are_erased(self):
        self.check_in(self.people[:1], hours=24 * 8)
        self.client.get(self.url)
        self.assertFalse(Checkin.objects.exists())

    def test_family_link(self):
        self.client.post(self.add, {"place": self.place.pk, "point": "38.55,68.77"})
        self.client.post(reverse("live:link"), {"action": "create"})
        first = reverse("live:family", args=[FamilyLink.objects.get().token])
        self.assertContains(self.client.get(self.url), first)
        self.client.logout()
        page = self.client.get(first)
        self.assertContains(page, "Озеро")
        self.assertContains(page, "38.55")
        self.assertEqual((page["Referrer-Policy"], page["X-Robots-Tag"]), ("no-referrer", "noindex, nofollow"))
        self.assertIn("no-store", page["Cache-Control"])
        self.client.force_login(self.people[0])
        self.client.post(reverse("live:link"), {"action": "create"})
        self.assertEqual(self.client.get(first).status_code, 404)
        second = reverse("live:family", args=[FamilyLink.objects.get().token])
        FamilyLink.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.get(second).status_code, 404)
        self.client.post(reverse("live:link"), {"action": "off"})
        self.assertFalse(FamilyLink.objects.exists())
