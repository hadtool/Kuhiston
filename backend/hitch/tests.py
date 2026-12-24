from datetime import timedelta

from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from booking.account import delete_account
from chat.models import Block, Complaint, Conversation, Message
from chat.service import Refused
from kuhiston.testing import LanguageTestCase, make_place
from live.models import FamilyLink
from places.models import City
from users.models import User

from . import service
from .models import Driver, HitchMatch, HitchPost, is_on_way

PLATE = "7777AA01"


class HitchCase(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.walker, self.driver, self.other = (
            User.objects.create_user(name, f"{name}@example.com", "pass") for name in ("walker", "driver", "other")
        )
        self.car = Driver.objects.create(user=self.driver, car="Opel, серая", plate=PLATE, phone="+992 900 00 00 00")
        self.dushanbe, self.khujand, self.khorog = (City.objects.get(code=code) for code in ("dushanbe", "khujand", "khorog"))
        self.lake = make_place("Искандеркуль", 39.07, 68.37)

    def post(self, author, kind="need", start=None, finish=None, **extra):
        return HitchPost.objects.create(**{
            "author": author, "kind": kind, "start_city": start or self.dushanbe, "finish_city": finish or self.khujand,
            "day": timezone.localdate(), "people": 1, **extra,
        })

    def go(self, user, name, *args, **data):
        self.client.force_login(user)
        return self.client.post(reverse(f"hitch:{name}", args=args), data, follow=True)

    def agree(self):
        post = self.post(self.walker)
        self.go(self.driver, "propose", post.pk)
        match = HitchMatch.objects.get()
        self.go(self.walker, "step", match.pk, "accept")
        match.refresh_from_db()
        return match


class PostTests(HitchCase):
    def form(self, **extra):
        return {"start": f"c{self.dushanbe.pk}", "finish": f"p{self.lake.pk}", "part": "now", "people": 2, "money": "share", "is_adult": "on", **extra}

    def test_publish(self):
        self.go(self.walker, "add", "need", **self.form())
        post = HitchPost.objects.get()
        self.assertEqual(post.direction("ru"), "Душанбе → Искандеркуль")
        self.assertLessEqual(post.expires_at, timezone.now() + timedelta(hours=2))

    def test_bad_forms(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        for wrong in ({"finish": f"c{self.dushanbe.pk}"}, {"note": "звони 900 12 34 56"}, {"part": "any", "day": yesterday},
                      {"part": "any", "day": timezone.localdate() + timedelta(days=15)}, {"people": 9}, {"start": "c999999"}):
            self.go(self.walker, "add", "need", **self.form(**wrong))
            self.assertFalse(HitchPost.objects.exists(), wrong)

    def test_border_and_lonely_pamir_points_are_not_offered(self):
        border = make_place("Пяндж", 37.2, 69.1, region="khatlon")
        pamir = make_place("Каракуль", 39.0, 73.5, region="gbao")
        self.client.force_login(self.walker)
        form = self.client.get(reverse("hitch:add", args=["need"])).context["form"]
        self.assertNotIn(f"p{border.pk}", form.fields["finish"].found)
        self.assertNotIn(f"p{pamir.pk}", form.fields["start"].found)
        self.assertIn(f"p{pamir.pk}", form.fields["finish"].found)

    def test_offer_needs_a_car(self):
        response = self.go(self.walker, "add", "offer", **self.form())
        self.assertRedirects(response, reverse("hitch:driver"))
        self.go(self.walker, "driver", car="Нива", plate="01-23 ab 01", phone="900 11 22 33")
        self.assertEqual(self.walker.driver.plate, "0123AB01")
        self.go(self.walker, "add", "offer", **self.form())
        self.assertEqual(HitchPost.objects.get().kind, "offer")

    def test_other_car_must_be_checked_again(self):
        Driver.objects.update(is_checked=True)
        data = {"car": self.car.car, "plate": PLATE, "phone": self.car.phone}
        self.go(self.driver, "driver", **data)
        self.car.refresh_from_db()
        self.assertTrue(self.car.is_checked)
        self.go(self.driver, "driver", **data | {"plate": "1111BB02"})
        self.car.refresh_from_db()
        self.assertFalse(self.car.is_checked)


class VisibilityTests(HitchCase):
    def page(self, user=None, **query):
        self.client.force_login(user) if user else self.client.logout()
        return self.client.get(reverse("hitch:list"), query)

    def test_who_sees_what(self):
        need = self.post(self.walker, note="Рюкзак и гитара")
        self.post(self.driver, "offer", people=3)
        self.assertNotContains(self.page(), "Рюкзак")
        self.assertNotContains(self.page(self.other), "Рюкзак")  # не водитель
        page = self.page(self.driver)
        self.assertContains(page, "Рюкзак")
        self.assertNotContains(page, "walker")
        page = self.page(self.walker)
        self.assertContains(page, "Opel")
        self.assertNotContains(page, PLATE)
        HitchPost.objects.filter(pk=need.pk).update(expires_at=timezone.now())
        self.assertNotContains(self.page(self.driver), "Рюкзак")

    def test_women_only(self):
        post = self.post(self.walker, women_only=True, note="Рюкзак")
        Driver.objects.update(is_woman=True)
        self.assertNotContains(self.page(self.driver), "Рюкзак")
        self.assertEqual(self.go(self.driver, "propose", post.pk).status_code, 404)
        Driver.objects.update(is_checked=True)
        self.assertContains(self.page(self.driver), "Рюкзак")

    def test_blocked_people_do_not_meet(self):
        post = self.post(self.walker, note="Рюкзак")
        Block.objects.create(who=self.walker, whom=self.driver)
        self.assertNotContains(self.page(self.driver), "Рюкзак")
        self.assertEqual(self.go(self.driver, "propose", post.pk).status_code, 404)

    def test_on_the_way(self):
        whole, half = (self.dushanbe, self.khujand), (self.dushanbe, self.lake)
        self.assertTrue(is_on_way(whole, half))
        self.assertFalse(is_on_way(half, whole))
        self.assertFalse(is_on_way(whole, (self.khujand, self.dushanbe)))
        self.assertFalse(is_on_way(whole, (self.dushanbe, self.khorog)))
        self.post(self.walker, note="Рюкзак", finish_city=None, finish_place=self.lake)
        self.assertContains(self.page(self.driver, start=f"c{self.dushanbe.pk}", finish=f"c{self.khujand.pk}"), "Рюкзак")
        self.assertNotContains(self.page(self.driver, start=f"c{self.khujand.pk}", finish=f"c{self.dushanbe.pk}"), "Рюкзак")


class RideTests(HitchCase):
    def test_plate_and_chat_open_after_consent(self):
        post = self.post(self.walker)
        self.go(self.driver, "propose", post.pk)
        self.assertNotContains(self.client.get(reverse("hitch:mine")), "walker")
        self.client.force_login(self.walker)
        self.assertContains(self.client.get(reverse("chat:list")), "Вам ответили про автостоп")
        self.assertContains(self.client.get(reverse("more")), 'class="count"')
        self.assertNotContains(self.client.get(reverse("hitch:mine")), PLATE)
        self.assertFalse(Conversation.objects.exists())
        match = HitchMatch.objects.get()
        self.assertEqual(self.go(self.driver, "step", match.pk, "accept").status_code, 200)  # за другого не согласиться
        self.assertFalse(Conversation.objects.exists())
        self.assertContains(self.go(self.walker, "step", match.pk, "accept"), "Вы договорились о поездке")
        self.assertTrue(Conversation.objects.get().is_open)
        self.assertContains(self.client.get(reverse("hitch:mine")), PLATE)
        post.refresh_from_db()
        self.assertTrue(post.is_closed)

    def test_family_sees_the_car(self):
        match = self.agree()
        self.go(self.driver, "step", match.pk, "board", share=1)
        self.assertFalse(FamilyLink.objects.exists())  # водитель не решает за пассажира
        self.go(self.walker, "step", match.pk, "board", share=1)
        self.client.logout()
        page = reverse("live:family", args=[FamilyLink.objects.get().token])
        self.assertContains(self.client.get(page), PLATE)
        self.go(self.walker, "step", match.pk, "arrive")
        self.assertContains(self.client.get(page), "Доехал(а):")
        HitchMatch.objects.update(boarded_at=timezone.now() - timedelta(hours=25))
        self.assertNotContains(self.client.get(page), PLATE)
        self.car.refresh_from_db()
        self.assertEqual(self.car.rides, 1)

    def test_family_does_not_see_without_consent(self):
        match = self.agree()
        FamilyLink.objects.create(user=self.walker, expires_at=timezone.now() + timedelta(days=3))
        self.go(self.walker, "step", match.pk, "board")
        self.assertNotContains(self.client.get(reverse("live:family", args=[FamilyLink.objects.get().token])), PLATE)

    def test_same_pair_counts_once(self):
        for _ride in range(2):
            match = HitchMatch.objects.create(
                post=self.post(self.walker), driver=self.driver, passenger=self.walker, people=1, status="boarded",
            )
            service.arrive(self.walker, match.pk)
        self.car.refresh_from_db()
        self.assertEqual(self.car.rides, 1)

    def test_seats_run_out_and_come_back(self):
        post = self.post(self.driver, "offer", people=2)
        first, second = service.propose(self.walker, post, 2), service.propose(self.other, post, 1)
        service.accept(self.driver, first.pk)
        second.refresh_from_db()
        self.assertEqual((post.free_seats, second.status), (0, "new"))
        with self.assertRaises(Refused):
            service.accept(self.driver, second.pk)
        extra = User.objects.create_user("extra", password="pass")
        with self.assertRaises(Refused):
            service.propose(extra, post, 1)
        service.cancel(self.walker, first.pk)
        self.assertEqual(post.free_seats, 2)
        self.assertTrue(service.propose(extra, post, 1))
        self.assertTrue(service.accept(self.driver, second.pk))  # место освободилось, и просьба снова жива
        self.assertEqual(HitchPost.objects.with_seats().get().free_seats, 1)

    def test_cancelled_ride_reopens_the_request(self):
        match = self.agree()
        self.go(self.driver, "step", match.pk, "cancel")
        self.assertFalse(HitchPost.objects.get().is_closed)
        self.go(self.driver, "propose", match.post_id)
        match.refresh_from_db()
        self.assertEqual(match.status, "new")
        self.go(self.walker, "step", match.pk, "decline")
        self.go(self.driver, "propose", match.post_id)
        match.refresh_from_db()
        self.assertEqual(match.status, "declined")  # отказ окончательный

    def test_driver_who_lost_the_check_cannot_take_a_woman(self):
        Driver.objects.update(is_woman=True, is_checked=True)
        self.go(self.driver, "propose", self.post(self.walker, women_only=True).pk)
        Driver.objects.update(is_checked=False)
        self.go(self.walker, "step", HitchMatch.objects.get().pk, "accept")
        self.assertEqual(HitchMatch.objects.get().status, "new")
        self.assertFalse(Conversation.objects.exists())

    def test_driver_cannot_vanish_during_the_ride(self):
        match = self.agree()
        self.go(self.walker, "step", match.pk, "board", share=1)
        self.client.force_login(self.driver)
        self.assertRedirects(self.client.post(reverse("users:delete"), {"password": "pass"}), reverse("hitch:mine"))
        self.assertTrue(User.objects.filter(pk=self.driver.pk).exists())

    def test_blocked_passenger_stays_nameless(self):
        self.go(self.driver, "propose", self.post(self.walker).pk)
        self.go(self.driver, "report", HitchMatch.objects.get().pk)
        self.assertNotContains(self.client.get(reverse("chat:list")), "walker")

    def test_stranger_cannot_touch_a_ride(self):
        match = self.agree()
        for action in ("cancel", "board", "arrive", "decline"):
            self.go(self.other, "step", match.pk, action)
            match.refresh_from_db()
            self.assertEqual(match.status, "agreed", action)
        self.assertEqual(self.go(self.other, "report", match.pk).status_code, 404)

    def test_complaint_cancels_and_blocks(self):
        match = self.agree()
        self.go(self.walker, "report", match.pk, reason="Просил деньги вперёд")
        match.refresh_from_db()
        self.assertEqual(match.status, "cancelled")
        self.assertIn(PLATE, Complaint.objects.get().evidence)
        self.assertTrue(Block.objects.filter(who=self.walker, whom=self.driver).exists())

    @override_settings(EMAIL_READY=True)
    def test_letters_have_no_personal_data(self):
        self.agree()
        self.assertEqual([letter.to[0] for letter in mail.outbox], ["walker@example.com", "driver@example.com"])
        for letter in mail.outbox:
            self.assertNotIn(PLATE, letter.body)
            self.assertNotIn("walker", letter.body)
        delete_account(self.driver, lambda name, language: "")
        self.assertEqual(mail.outbox[-1].to, ["walker@example.com"])
        self.assertFalse(HitchMatch.objects.exists() or Message.objects.exists())

    def test_old_posts_are_deleted(self):
        self.agree()
        HitchPost.objects.update(expires_at=timezone.now() - timedelta(days=31))
        self.client.get(reverse("hitch:list"))
        self.assertFalse(HitchMatch.objects.exists())
