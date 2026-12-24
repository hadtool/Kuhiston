import html
import re
from datetime import timedelta
from urllib.parse import urlencode

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from kuhiston.testing import make_place
from places.models import City
from routes.models import Route, RouteStop
from users.models import User

from .models import CompanionPost
from .views import CONTACTS_PER_DAY


class CompanionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.anna = User.objects.create_user("anna", password="x")
        self.place = make_place()
        self.url = reverse("companions:list")
        self.add = reverse("companions:add")
        self.data = {
            "start_city": City.objects.get(code="dushanbe").pk, "start_date": timezone.localdate() + timedelta(days=9),
            "days": 7, "seats": 2, "note": "Едем на Памир, делим джип", "contact": "@anna_t", "is_adult": "on",
        }

    def post(self, **extra):
        fields = {k: v for k, v in self.data.items() if k not in {"start_city", "is_adult"}}
        return CompanionPost.objects.create(author=self.anna, start_city_id=self.data["start_city"], **{**fields, **extra})

    def login(self, name):
        user, _created = User.objects.get_or_create(username=name)
        self.client.force_login(user)
        return user

    def test_post_with_a_plan_and_contact_only_for_members(self):
        self.assertEqual(self.client.get(self.add).status_code, 302)
        self.client.force_login(self.anna)
        # Старт «Моё местоположение» — это точные координаты дома: на доску они попасть не должны.
        plan = f"start=38.5731,68.7864&days=3&month=1&fixed={self.place.pk}&evil=<script>"
        self.client.post(f"{self.add}?{urlencode({'plan': plan})}", self.data)
        post = CompanionPost.objects.get()
        month = post.start_date.month
        self.assertEqual(post.plan_query, f"start=dushanbe&days=7&month={month}&fixed={self.place.pk}")
        contact = reverse("companions:contact", args=[post.pk])
        self.assertNotContains(self.client.get(self.url), "@anna_t")
        self.assertEqual(self.client.get(contact).status_code, 405)
        page = self.client.post(contact)
        self.assertContains(page, "@anna_t")
        self.assertIn("no-store", page["Cache-Control"])
        self.client.logout()
        page = self.client.get(self.url)
        self.assertContains(page, "делим джип")
        self.assertContains(page, self.place.name_ru)
        self.assertNotContains(page, "@anna_t")
        self.assertEqual(self.client.post(contact).status_code, 302)

    def test_email_as_username_is_not_shown(self):
        User.objects.filter(pk=self.anna.pk).update(username="anna@example.com")
        self.post()
        self.assertNotContains(self.client.get(self.url), "anna@example.com")

    def test_ready_route_can_be_offered_to_companions(self):
        route = Route.objects.create(name_ru="Кольцо", duration_days=4, moderation_status="published")
        RouteStop.objects.create(route=route, place=self.place, day=1, order=0)
        page = self.client.get(reverse("routes:detail", args=[route.pk]))
        link = re.search(r'href="(/companions/add/[^"]+)"', page.content.decode())[1]
        self.client.force_login(self.anna)
        form = self.client.get(html.unescape(link))
        self.assertContains(form, "К объявлению приложим ваш план")
        self.assertContains(form, 'value="4"')

    def test_contacts_cannot_be_harvested(self):
        contact = reverse("companions:contact", args=[self.post().pk])
        self.login("collector")
        codes = [self.client.post(contact).status_code for _ in range(CONTACTS_PER_DAY + 1)]
        self.assertEqual((codes[-2], codes[-1]), (200, 302))

    def test_bad_input_is_rejected(self):
        self.client.force_login(self.anna)
        today = timezone.localdate()
        for change in (
            {"contact": "позвони"}, {"start_date": today - timedelta(days=1)}, {"start_date": "9999-12-31"},
            {"days": 99}, {"seats": 0}, {"is_adult": ""},
        ):
            self.assertEqual(self.client.post(self.add, {**self.data, **change}).status_code, 200, change)
        self.assertFalse(CompanionPost.objects.exists())

    def test_past_and_rude_posts_are_not_shown_and_old_ones_are_erased(self):
        today = timezone.localdate()
        old = self.post(start_date=today - timedelta(days=31), note="Старое")
        self.post(start_date=today - timedelta(days=1), note="Вчерашнее")
        self.client.force_login(self.anna)
        self.client.post(self.add, {**self.data, "note": "Все дурак"})
        self.assertContains(self.client.get(self.url), "Проверяет модератор")  # автор видит и может удалить
        self.client.logout()
        page = self.client.get(self.url)
        for text in ("Старое", "Вчерашнее", "дурак"):
            self.assertNotContains(page, text)
        self.assertFalse(CompanionPost.objects.filter(pk=old.pk).exists())

    def test_three_active_posts_at_most_and_only_the_author_deletes(self):
        posts = [self.post() for _ in range(3)]
        self.client.force_login(self.anna)
        self.client.post(self.add, self.data)
        self.assertEqual(CompanionPost.objects.count(), 3)
        close = reverse("companions:close", args=[posts[0].pk])
        self.login("stranger")
        self.assertEqual(self.client.post(close).status_code, 404)
        self.client.force_login(self.anna)
        self.client.post(close)
        self.client.post(self.add, self.data)
        self.assertEqual(CompanionPost.objects.count(), 3)

    def test_three_people_hide_a_post_and_moderator_has_the_last_word(self):
        report = reverse("companions:report", args=[self.post().pk])
        for name in ("one", "one", "two"):
            self.login(name)
            self.client.post(report)
        self.assertContains(self.client.get(self.url), "делим джип")
        self.login("three")
        self.client.post(report)
        self.assertNotContains(self.client.get(self.url), "делим джип")
        CompanionPost.objects.update(is_hidden=False)
        self.login("four")
        self.client.post(report)
        self.assertContains(self.client.get(self.url), "делим джип")
