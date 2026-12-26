import xml.etree.ElementTree as ET
from datetime import timedelta
from unittest import mock
from urllib.parse import urlencode

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from booking.models import BookingCategory, BookingObject, BookingRequest
from kuhiston import routing
from kuhiston.testing import make_place
from roads.models import RoadReport, RoadSegment
from users.models import User

from .planner import Candidate, build_schedule, improve_order, path_minutes, plan_order
from .service import _altitude_warning


def line(*positions):
    """Матрица дорог между точками на прямой: минуты = разница координат."""
    return [[abs(a - b) for b in positions] for a in positions]


class PlannerTests(SimpleTestCase):
    def test_visit_moves_to_next_day_when_it_does_not_fit(self):
        road = line(0, 100, 200)
        days = build_schedule([1, 2], [0, 200, 200], road, road, 480)
        self.assertEqual([[e.kind for e in d.events] for d in days], [["drive", "visit", "drive"], ["visit"]])

    def test_long_road_is_split_between_days(self):
        road = line(0, 1000)
        days = build_schedule([1], [0, 60], road, road, 480)
        self.assertEqual([round(d.drive_minutes) for d in days], [480, 480, 40])
        self.assertEqual([d.events[0].arrives for d in days], [False, False, True])
        self.assertAlmostEqual(sum(d.drive_km for d in days), 1000)

    def test_no_day_is_longer_than_allowed(self):
        road = line(0, 130, 310, 700, 90)
        for day in build_schedule([1, 2, 3, 4], [0, 90, 240, 60, 300], road, road, 360, True):
            self.assertLessEqual(day.drive_minutes + day.visit_minutes, 360 + 1e-6)

    def test_improve_order_removes_backtracking(self):
        road = line(0, 10, 20, 30, 40)
        order = improve_order([3, 1, 4, 2], road, False)
        self.assertEqual(path_minutes(order, road, False), 40)

    def test_plan_fits_the_requested_days(self):
        road = line(0, 60, 120, 180, 900)
        candidates = [Candidate(i, 120) for i in range(1, 5)]
        order, _ = plan_order(candidates, road, road, 2, 480, return_to_start=True)
        self.assertNotIn(4, order)
        self.assertTrue(order)
        self.assertLessEqual(len(build_schedule(order, [0] + [120] * 4, road, road, 480, True)), 2)

    def test_required_place_wins_and_impossible_is_reported(self):
        road = line(0, 10, 200, 5000)
        candidates = [Candidate(11, 60, 100), Candidate(12, 200, 0.1), Candidate(13, 60, 1)]
        order, skipped = plan_order(candidates, road, road, 1, 480, must=[12, 13])
        self.assertIn(2, order)
        self.assertEqual(list(skipped), [13])

    def test_first_named_place_wins_when_there_is_no_room(self):
        road = line(0, 60, 200)
        candidates = [Candidate(11, 300, 1), Candidate(12, 60, 1)]
        for must, left in [([11, 12], [12]), ([12, 11], [11])]:
            self.assertEqual(plan_order(candidates, road, road, 1, 420, must=must)[1], left)

    def test_altitude_rule(self):
        self.assertFalse(_altitude_warning(800, 2900))
        self.assertTrue(_altitude_warning(800, 3600))
        self.assertFalse(_altitude_warning(3200, 3600))
        self.assertTrue(_altitude_warning(3000, 3900))
        self.assertFalse(_altitude_warning(800, None))


class PlanApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        patcher = mock.patch.object(routing, "_get_json", side_effect=OSError)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.near = make_place("Музей", 38.57, 68.79, category="culture", visit_minutes=60)
        self.fort = make_place("Крепость", 38.49, 68.59, visit_minutes=90, recommended_seasons=["spring"])
        self.high = make_place("Мургаб", 38.17, 73.967, region="gbao", elevation_m=3618, category="nature")
        self.hidden = make_place("Черновик", 38.56, 68.78, moderation_status="pending")

    def plan(self, **params):
        response = self.client.get("/api/plan/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_only_published_places(self):
        plan = self.plan(days=1)
        self.assertIn(self.near.pk, plan["order"])
        self.assertNotIn(self.hidden.pk, self.plan(must=self.hidden.pk)["order"])
        self.assertNotIn(self.hidden.pk, self.plan(fixed=self.hidden.pk)["order"])

    def test_filters(self):
        self.assertEqual(self.plan(interests="culture")["order"], [self.near.pk])
        self.assertNotIn(self.fort.pk, self.plan(month=1)["order"])

    def test_pamir_trip_warns_about_permit_and_altitude(self):
        plan = self.plan(days=10, must=self.high.pk)
        codes = {w["code"] for w in plan["warnings"]}
        self.assertLessEqual({"permit", "border", "long_drive", "altitude"}, codes)
        visit = next(e for d in self.plan(days=1)["days"] for e in d["events"] if e["kind"] == "visit")
        self.assertIn(visit["name"], visit["local_names"])
        self.assertFalse({"permit", "border"} & {w["code"] for w in self.plan(days=1)["warnings"]})
        type(self.near).objects.filter(pk=self.near.pk).update(near_border=True)
        self.assertIn("border", {w["code"] for w in self.plan(days=1)["warnings"]})

    def test_warns_about_a_closed_road_only_when_the_trip_uses_it(self):
        """Маршрут на Памир идёт через Калаи-Хумб; дорога на Худжанд ему не мешает."""
        def drawn(url):
            # Вместо OSRM — прямые линии через те же точки, но «настоящим» ответом.
            if "/route/" not in url:
                return {"code": "NoTable"}
            points = [[float(n) for n in p.split(",")] for p in url.split("/driving/")[1].split("?")[0].split(";")]
            legs = [{"distance": 1000, "duration": 60, "steps": [{"geometry": {"coordinates": [a, b]}}]}
                    for a, b in zip(points, points[1:])]
            return {"code": "Ok", "routes": [{"legs": legs}]}

        on_the_way = RoadSegment.objects.get(name_ru="Калаи-Хумб — Рушан — Хорог")
        on_the_way.checkpoints = "37.9748,71.1732"  # середина прямой между городами
        on_the_way.save()
        elsewhere = RoadSegment.objects.get(name_ru="Душанбе — Айни — Худжанд")
        driver = User.objects.create_user("driver", password="x")
        today = timezone.localdate()
        reports = [RoadReport.objects.create(segment=s, author=driver, status="closed", travelled_on=today,
                                             comment="Сошёл сель") for s in (on_the_way, elsewhere)]
        texts = lambda: [w["text"] for w in self.plan(days=10, fixed=self.high.pk)["warnings"] if w["code"] == "road"]  # noqa: E731
        with mock.patch.object(routing, "_get_json", side_effect=drawn):
            cache.clear()
            self.assertEqual(len(texts()), 1)
            self.assertIn("Рушан", texts()[0])
            self.assertIn("Сошёл сель", texts()[0])
            roads = self.plan(days=10, fixed=self.high.pk)["roads"]
            self.assertEqual([(r["name"], r["status"]) for r in roads], [("Калаи-Хумб — Рушан — Хорог", "closed")])
            RoadReport.objects.filter(segment=on_the_way).update(is_hidden=True)
            road = self.plan(days=10, fixed=self.high.pk)["roads"][0]
            self.assertEqual((road["label"], road["status"]), ("Нет свежих отчётов", None))
            RoadReport.objects.update(is_hidden=False)
        cache.clear()
        self.assertEqual(len(texts()), 2)  # сервис дорог молчит: лучше предупредить обо всех
        reports[0].travelled_on = today - timedelta(days=30)
        reports[0].save()
        RoadReport.objects.create(segment=elsewhere, author=self.driver_two(), status="open", travelled_on=today)
        self.assertEqual(texts(), [])  # один отчёт устарел, другой сменился на «открыто»

    def driver_two(self):
        return User.objects.create_user("driver-two", password="x")

    def test_altitude_warning_covers_nights_on_the_road(self):
        """Ночёвка в пути сразу за Мургабом — это всё ещё больше 3000 метров."""
        plan = self.plan(days=10, fixed=self.high.pk)
        after = next(i for i, d in enumerate(plan["days"]) if any(e["kind"] == "visit" for e in d["events"]))
        self.assertTrue(any(d["altitude_warning"] for d in plan["days"][:after + 1]))

    def test_fixed_order_is_respected(self):
        order = [self.fort.pk, self.near.pk]
        plan = self.plan(fixed=",".join(map(str, order)), month=1)
        self.assertEqual(plan["order"], order)
        self.assertIn({"code": "season", "place_id": self.fort.pk}, plan["warnings"])

    def test_bad_input(self):
        self.assertEqual(self.client.get("/api/plan/", {"start": "abc"}).status_code, 400)
        self.assertEqual(self.plan(days="abc", month="99", pace="x", must="a,,1e9")["days_requested"], 3)
        self.assertEqual(self.plan(interests="nothing")["order"], [])
        self.assertEqual(self.client.get("/plan/gpx/", {"interests": "nothing"}).status_code, 400)

    def test_promotion_does_not_buy_a_place_in_the_plan(self):
        before = self.plan(days=2)["order"]
        type(self.fort).objects.filter(pk=self.fort.pk).update(is_promoted=True)
        self.assertEqual(self.plan(days=2)["order"], before)

    def test_night_links_to_booking_nearby(self):
        category = BookingCategory.objects.create(code="stay", name_ru="Жильё", name_en="Stay", name_tg="Манзил")
        house = BookingObject.objects.create(
            name_ru="Дом", name_en="House", name_tg="Хона", category=category, region=self.high.region,
            latitude=38.17, longitude=73.97,
        )
        house.places.add(self.high)
        # 420 минут осмотра не помещаются после дороги: ночуем у самого места.
        type(self.high).objects.filter(pk=self.high.pk).update(visit_minutes=420)
        links = lambda: [d["night"]["booking_url"] for d in self.plan(fixed=self.high.pk)["days"] if d["night"]]  # noqa: E731
        self.assertIn(f"/booking/?place={self.high.pk}", links())
        house.is_active = False
        house.save()
        self.assertEqual(set(links()), {None})

    def test_plan_can_be_sent_to_a_guide(self):
        guide = BookingObject.objects.create(
            name_ru="Гид", name_en="Guide", name_tg="Роҳбалад", category=BookingCategory.objects.get(code="guide"),
            region=self.near.region, latitude=38.57, longitude=68.79, price_from="300.00", price_unit="day",
        )
        guide.places.add(self.near, self.fort)
        plan = self.plan(fixed=f"{self.near.pk},{self.fort.pk}")
        self.assertEqual([(h["name"], h["covers"], h["price"]) for h in plan["helpers"]], [("Гид", 2, "от 300 сомони за день")])
        self.assertEqual(self.plan(fixed=self.high.pk)["helpers"], [])
        self.client.force_login(User.objects.create_user("guest", password="x"))
        address = guide.get_absolute_url()
        page = self.client.get(address, {"plan": f"start=dushanbe&days=3&fixed={self.near.pk},{self.fort.pk}&evil=1"})
        self.assertContains(page, f"/plan/?start=dushanbe&amp;days=3&amp;fixed={self.near.pk},{self.fort.pk}")
        self.assertNotContains(page, "evil=1")
        for bad in ("fixed=<script>", "days=3", "x"):
            self.assertNotContains(self.client.get(address, {"plan": bad}), "Открыть план")
        # Даже если гость написал свой комментарий, план уйдёт вместе с заявкой.
        query = urlencode({"plan": f"fixed={self.near.pk}"})
        self.client.post(f"{address}?{query}", {"tourist_name": "Анна", "tourist_contact": "@anna_t", "notes": "Нас двое"})
        self.assertEqual(
            BookingRequest.objects.get().notes, f"Нас двое\nХочу поехать по этому плану: http://testserver/plan/?fixed={self.near.pk}",
        )

    def test_gpx_is_valid_xml_with_escaped_names(self):
        type(self.near).objects.filter(pk=self.near.pk).update(name_ru="Музей <А&Б>")
        response = self.client.get("/plan/gpx/", {"fixed": self.near.pk})
        self.assertEqual(response["Content-Type"], "application/gpx+xml")
        space = {"g": "http://www.topografix.com/GPX/1/1"}
        names = [n.text for n in ET.fromstring(response.content).findall("g:wpt/g:name", space)]
        self.assertIn("Музей <А&Б>", names)
