import re
from unittest import mock
from urllib.error import HTTPError

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from . import routing, weather
from .geo import haversine_km, parse_pair, parse_point
from .seasons import is_good_month, normalize_seasons, season_labels, season_of_month
from .testing import make_place

DUSHANBE = (38.5598, 68.787)
BOKHTAR = (37.8364, 68.7803)
KHUJAND = (40.2833, 69.6333)
MURGHAB = (38.17, 73.967)
YAMCHUN = (36.95, 72.0)


class GeoTests(SimpleTestCase):
    def test_distance(self):
        self.assertAlmostEqual(haversine_km(*DUSHANBE, *KHUJAND), 205, delta=5)

    def test_rejects_garbage(self):
        for lat, lng in [("abc", "1"), (None, "1"), ("nan", "1"), ("inf", "1"), ("91", "0"), ("0", "181")]:
            with self.subTest(lat=lat, lng=lng), self.assertRaises(ValueError):
                parse_point(lat, lng)
        for value in ["", None, "1", "1,2,3"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_pair(value)
        self.assertEqual(parse_pair("38.5,68.7"), (38.5, 68.7))


class SeasonTests(SimpleTestCase):
    def test_codes_from_any_language(self):
        self.assertEqual(normalize_seasons(["Весна", "summer", "тирамоҳ", "весна", "чушь"]), ["spring", "summer", "autumn"])

    def test_labels_follow_language(self):
        with translation.override("en"):
            self.assertEqual(season_labels(["весна"]), ["spring"])
        with translation.override("tg"):
            self.assertEqual(season_labels(["spring"]), ["баҳор"])

    def test_months(self):
        self.assertEqual([season_of_month(m) for m in (12, 2, 3, 6, 9, 11)],
                         ["winter", "winter", "spring", "summer", "autumn", "autumn"])
        self.assertTrue(is_good_month([], 1))
        self.assertFalse(is_good_month(["summer"], 1))


def fake_osrm(url):
    """Ответ OSRM: каждый отрезок — 60 км и час."""
    path = url.split("?")[0]
    points = [[float(n) for n in pair.split(",")] for pair in path.rsplit("/", 1)[1].split(";")]
    if "/table/" in path:
        size = len(points)
        return {"code": "Ok", "durations": [[3600] * size] * size, "distances": [[60000] * size] * size}
    legs = [
        {"distance": 60000, "duration": 3600, "steps": [{"geometry": {"coordinates": [a, b]}}]}
        for a, b in zip(points, points[1:])
    ]
    return {"code": "Ok", "routes": [{"legs": legs}]}


class RoutingTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_profile_selects_its_own_server(self):
        with mock.patch.object(routing, "_get_json", side_effect=fake_osrm) as get:
            routing.route_path([DUSHANBE, KHUJAND], "foot")
            routing.route_path([DUSHANBE, KHUJAND], "driving")
        walking, driving = (call.args[0] for call in get.call_args_list)
        self.assertNotEqual(walking.split("/route/")[0], driving.split("/route/")[0])

    def test_network_failure_falls_back_to_estimate(self):
        with mock.patch.object(routing, "_get_json", side_effect=OSError):
            path = routing.route_path([DUSHANBE, KHUJAND])
            km, minutes, source = routing.travel_matrix([DUSHANBE, KHUJAND])
        self.assertEqual(path["source"], "fallback")
        self.assertGreater(path["distance_km"], 205)
        self.assertEqual(source, "fallback")
        self.assertEqual(km[0][0], 0)
        self.assertGreater(minutes[0][1], 60)

    def test_backup_server_answers_when_the_main_one_is_down(self):
        main = routing.OSRM_URLS["driving"]

        def flaky(url):
            if url.startswith(main):
                raise TimeoutError
            return fake_osrm(url)

        with mock.patch.object(routing, "_get_json", side_effect=flaky) as get:
            self.assertEqual(routing.route_path([DUSHANBE, KHUJAND])["source"], "osrm")
            routing.route_path([KHUJAND, DUSHANBE])
        # Второй запрос уже не ждёт отказавший сервер.
        self.assertEqual([call.args[0].startswith(main) for call in get.call_args_list], [True, False, False])

    def test_point_without_roads_does_not_switch_the_server_off(self):
        no_route = HTTPError("url", 400, "NoRoute", None, None)
        with mock.patch.object(routing, "_get_json", side_effect=no_route) as get:
            self.assertEqual(routing.route_path([DUSHANBE, KHUJAND])["source"], "fallback")
            routing.route_path([KHUJAND, DUSHANBE])
        self.assertEqual(get.call_count, 2)

    def test_same_request_is_cached(self):
        with mock.patch.object(routing, "_get_json", side_effect=fake_osrm) as get:
            routing.route_path([DUSHANBE, KHUJAND])
            routing.route_path([DUSHANBE, KHUJAND])
        self.assertEqual(get.call_count, 1)

    def test_road_to_pamir_stays_inside_the_country(self):
        """Без промежуточных точек OSRM ведёт через Афганистан или Киргизию."""
        self.assertEqual(routing._via(DUSHANBE, KHUJAND), [])
        self.assertEqual(routing._via(KHUJAND, MURGHAB), [routing.KALAIKHUMB, routing.KHOROG])
        south = [routing.WORKS_SOUTH, routing.WORKS_NORTH, routing.KALAIKHUMB, routing.KHOROG]
        self.assertEqual(routing._via(BOKHTAR, YAMCHUN), south)
        self.assertEqual(routing._via(YAMCHUN, BOKHTAR), south[::-1])
        self.assertEqual(routing._via(MURGHAB, YAMCHUN), [])

    def test_hidden_points_do_not_add_legs(self):
        with mock.patch.object(routing, "_get_json", side_effect=fake_osrm):
            path = routing.route_path([DUSHANBE, KHUJAND, MURGHAB])
            km, _, _ = routing.travel_matrix([DUSHANBE, KHUJAND, MURGHAB])
        self.assertEqual([leg["distance_km"] for leg in path["legs"]], [60, 180])
        self.assertEqual(len(km), 3)
        self.assertEqual(km[1][2], 180)
        self.assertEqual(path["legs"][1]["coordinates"][-1], [73.967, 38.17])


class WeatherTests(TestCase):
    DAILY = {
        "time": ["2026-07-01", "2026-07-02"], "weather_code": [0, None],
        "temperature_2m_max": [30.4, None], "temperature_2m_min": [15.6, None],
        "precipitation_sum": [0, None], "wind_speed_10m_max": [3, None],
    }

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.url = reverse("api-place-weather", args=[make_place().pk])

    def test_forecast_skips_days_without_data(self):
        with mock.patch.object(weather, "_fetch", return_value=self.DAILY):
            days = self.client.get(self.url).json()["days"]
        self.assertEqual([(d["date"], d["t_max"], d["label"]) for d in days], [("2026-07-01", 30, "ясно")])
        self.assertEqual(days[0]["weekday"], "Ср")

    def test_unavailable_service_is_not_a_server_error(self):
        with mock.patch.object(weather, "_fetch", side_effect=OSError):
            self.assertLess(self.client.get(self.url).status_code, 504)


class PwaTests(TestCase):
    def worker(self):
        response = self.client.get("/sw.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn("javascript", response["Content-Type"])
        return response.content.decode()

    def test_worker_is_served_from_root(self):
        self.assertIn(reverse("sos"), self.worker())

    def test_private_pages_are_never_cached(self):
        pattern = re.search(r"PUBLIC_PAGE = /(.+)/;", self.worker()).group(1).replace(r"\/", "/")
        for url in ["/", "/places/", "/places/7/", "/plan/", "/sos/", "/me/"]:
            self.assertRegex(url, pattern)
        for url in ["/booking/my/", "/booking/mine/", "/admin/", "/users/login/", "/volunteer/places/add/"]:
            self.assertNotRegex(url, pattern)

    def test_manifest_and_service_files(self):
        self.assertEqual(self.client.get("/manifest.webmanifest").json()["scope"], "/")
        self.assertContains(self.client.get("/robots.txt"), "Sitemap:")
        place = make_place()
        self.assertContains(self.client.get("/sitemap.xml"), place.get_absolute_url())


class PagesInAllLanguagesTests(TestCase):
    def test_public_pages(self):
        place = make_place(recommended_seasons=["spring"], elevation_m=3200, region="gbao", opening_hours="Круглосуточно")
        urls = ["/", "/places/", place.get_absolute_url(), "/plan/", "/me/", "/sos/", "/offline/", "/donate/",
                "/booking/", "/users/login/", "/users/signup/"]
        expected = {"ru": "весна", "en": "spring", "tg": "баҳор"}
        for language, season in expected.items():
            self.client.cookies["django_language"] = language
            for url in urls:
                with self.subTest(language=language, url=url):
                    self.assertContains(self.client.get(url), f'<html lang="{language}"')
            self.assertContains(self.client.get(place.get_absolute_url()), season)
            hours = {"ru": "Круглосуточно", "en": "Open 24 hours", "tg": "Шабонарӯзӣ"}[language]
            self.assertContains(self.client.get(place.get_absolute_url()), hours)
            self.assertEqual(self.client.get(f"/api/places/{place.pk}/").json()["opening_hours"], hours)


class ErrorPageTests(TestCase):
    def test_not_found_page_is_translated(self):
        self.client.cookies["django_language"] = "en"
        self.assertContains(self.client.get("/no-such-page/"), "Page not found", status_code=404)

    def test_server_error_page_renders_without_context(self):
        from django.views.defaults import server_error

        response = server_error(self.client.get("/sos/").wsgi_request)
        self.assertContains(response, "/sos/", status_code=500)


class TranslationTests(SimpleTestCase):
    def test_every_string_is_translated(self):
        """Новая строка без перевода показалась бы туристу по-русски."""
        for language in ("en", "tg"):
            text = (settings.PROJECT_ROOT / "frontend/locale" / language / "LC_MESSAGES/django.po").read_text("utf-8")
            entries = re.split(r"\n\n", text)[1:]
            missing = [e for e in entries if re.search(r'msgstr(\[\d\])? ""(?!\n")', e) or ", fuzzy" in e]
            self.assertEqual(missing, [], language)
