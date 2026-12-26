from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.http import QueryDict
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from kuhiston.testing import LanguageTestCase, make_place
from trips.service import _load_places, parse_params, share_query
from users.models import User

from .models import Ballot, Board


class BoardTests(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.author = User.objects.create_user("author", password="x")
        self.client.force_login(self.author)
        self.places = [make_place(f"Место {n}", 38.5 + n / 10, 68.8) for n in range(4)]
        self.plan = f"start=dushanbe&days=4&month=7&pace=normal&return=1&fixed={','.join(str(p.pk) for p in self.places[:3])}"

    def make(self, plan=None):
        response = self.client.post(reverse("together:create"), {"plan": plan or self.plan})
        return Board.objects.order_by("-pk").first(), response

    def vote(self, board, name, marks, client=None, days=4, pace="normal"):
        client = client or Client()
        data = {"name": name, "days": days, "pace": pace, **{f"place-{place.pk}": mark for place, mark in zip(self.places, marks)}}
        return client, client.post(reverse("together:board", args=[board.token]), data)

    def test_friends_vote_without_account_and_the_plan_changes(self):
        board, response = self.make()
        self.assertRedirects(response, reverse("together:board", args=[board.token]))
        self.vote(board, "Анна", [1, -1, 0], days=6, pace="relaxed")
        self.vote(board, "Боб", [1, -1, 1], days=5, pace="relaxed")
        self.vote(board, "Карим", [-1, 1, 0], days=3)
        page = self.client.get(reverse("together:board", args=[board.token]))
        self.assertContains(page, "Хотят: Анна, Боб")
        query = QueryDict(page.context["common_url"].split("?")[1])
        first, second, third, _fourth = self.places
        self.assertEqual(query["must"], f"{first.pk},{third.pk}")
        self.assertEqual((query["skip"], query["days"], query["pace"], query["start"]), (str(second.pk), "5", "relaxed", "dushanbe"))
        self.assertNotIn("fixed", query)
        chosen = _load_places(parse_params(query, "ru"))
        self.assertNotIn(second, chosen)
        self.assertIn(first, chosen)

    def test_one_browser_one_vote(self):
        board, _response = self.make()
        friend, _response = self.vote(board, "Анна", [1, 0, 0])
        self.vote(board, "Анна", [-1, 0, 0], friend)
        self.assertEqual(Ballot.objects.get().marks, {str(self.places[0].pk): -1})
        self.assertContains(friend.get(reverse("together:board", args=[board.token])), "Изменить голос")

    def test_nobody_gets_the_exact_start(self):
        board, _response = self.make(self.plan.replace("start=dushanbe", "start=38.55911,68.78701"))
        self.assertNotIn("38.55911", board.plan_query)
        self.assertNotContains(Client().get(reverse("together:board", args=[board.token])), "38.55911")

    def test_bad_ballots(self):
        board, _response = self.make()
        for name, marks, days in [("t.me/spam", [1], 3), ("", [1], 3), ("Анна", [7], 3), ("Анна", [1], 99)]:
            self.assertEqual(self.vote(board, name, marks, days=days)[1].status_code, 200)
        self.assertFalse(Ballot.objects.exists())
        self.vote(board, "<b>Анна</b>", [1])
        self.assertNotContains(self.client.get(reverse("together:board", args=[board.token])), "<b>Анна</b>")

    def test_limits(self):
        board, _response = self.make()
        with mock.patch("together.views.MAX_BALLOTS", 2):
            for name in "абв":
                self.vote(board, name, [1])
        self.assertEqual(Ballot.objects.count(), 2)
        for number in range(12):
            self.make(self.plan.replace("days=4", f"days={number + 1}"))
        self.assertEqual(Board.objects.count(), 10)

    def test_only_the_author_deletes(self):
        board, _response = self.make()
        url = reverse("together:delete", args=[board.token])
        stranger = Client()
        stranger.force_login(User.objects.create_user("stranger", password="x"))
        self.assertEqual(stranger.post(url).status_code, 404)
        self.client.post(url)
        self.assertEqual(Client().get(reverse("together:board", args=[board.token])).status_code, 404)

    def test_old_board_closes(self):
        board, _response = self.make()
        Board.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(Client().get(reverse("together:board", args=[board.token])).status_code, 404)
        self.client.get(reverse("together:mine"))
        self.assertFalse(Board.objects.exists())

    def test_deleted_while_a_friend_was_choosing(self):
        board, _response = self.make()

        def delete_first(*args):
            Board.objects.all().delete()
            return False
        with mock.patch("together.views.often", delete_first):
            self.assertEqual(self.vote(board, "Анна", [1])[1].status_code, 404)

    def test_same_plan_same_link(self):
        first, _response = self.make()
        self.assertEqual(self.make()[0], first)

    def test_link_parameters_stay_short(self):
        self.assertEqual(share_query(QueryDict("fixed=1&start=" + "ж" * 300)), "fixed=1")

    def test_without_a_plan(self):
        for plan in ["", "days=3", "fixed=<script>"]:
            self.assertEqual(self.client.get(reverse("together:create"), {"plan": plan}).url, reverse("trips:plan"))
