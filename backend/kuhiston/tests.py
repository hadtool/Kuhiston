import gettext
import json
import re
from datetime import timedelta
from unittest import mock
from urllib.error import HTTPError

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone, translation

from booking.models import BookingCategory, BookingObject, BookingRequest
from places.models import Country
from routes.models import Route, RouteStop
from users.models import User

from . import routing, stats, weather
from .geo import haversine_km, parse_pair, parse_point
from .seasons import is_good_month, normalize_seasons, season_labels, season_of_month
from .testing import LanguageTestCase, make_place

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

    def test_road_to_fergana_valley_stays_inside_uzbekistan(self):
        samarkand, kokand, tashkent = (39.655, 66.976), (40.538, 70.9375), (41.311, 69.28)
        self.assertEqual(routing._via(samarkand, kokand), [routing.TASHKENT])
        self.assertEqual(routing._via(kokand, samarkand), [routing.TASHKENT])
        self.assertEqual(routing._via(tashkent, kokand), [])
        self.assertEqual(routing._via(samarkand, tashkent), [])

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
        for url in ["/", "/places/", "/places/7/", "/plan/", "/sos/", "/me/", "/before/", "/start/", "/en/before/"]:
            self.assertRegex(url, pattern)
        for url in ["/booking/my/", "/booking/mine/", "/admin/", "/users/login/", "/volunteer/places/add/"]:
            self.assertNotRegex(url, pattern)

    def test_manifest_and_service_files(self):
        self.assertEqual(self.client.get("/manifest.webmanifest").json()["scope"], "/")
        self.assertContains(self.client.get("/robots.txt"), "Sitemap:")
        place = make_place()
        self.assertContains(self.client.get("/sitemap.xml"), place.get_absolute_url())


class PagesInAllLanguagesTests(LanguageTestCase):
    def test_public_pages(self):
        place = make_place(recommended_seasons=["spring"], elevation_m=3200, region="gbao", opening_hours="Круглосуточно")
        urls = ["/", "/places/", f"/places/{place.pk}/", "/plan/", "/me/", "/sos/", "/offline/", "/donate/", "/before/", "/companions/", "/volunteer/", "/tours/", "/live/", "/rides/", "/hitch/", "/hosting/", "/hosting/me/", "/tours/agency/", "/more/", "/privacy/",
                "/booking/", "/users/login/", "/users/signup/", "/routes/"]
        expected = {"ru": "весна", "en": "spring", "tg": "баҳор"}
        for language, season in expected.items():
            prefix = "" if language == "ru" else f"/{language}"
            for url in urls:
                with self.subTest(language=language, url=url):
                    self.assertContains(self.client.get(prefix + url), f'<html lang="{language}"')
            self.assertContains(self.client.get(prefix + f"/places/{place.pk}/"), season)
            hours = {"ru": "Круглосуточно", "en": "Open 24 hours", "tg": "Шабонарӯзӣ"}[language]
            self.assertContains(self.client.get(prefix + f"/places/{place.pk}/"), hours)
            self.assertEqual(self.client.get(f"{prefix}/api/places/{place.pk}/").json()["opening_hours"], hours)


class LanguageAddressTests(LanguageTestCase):
    def go(self, accept, **extra):
        return self.client.get("/", headers={"accept-language": accept, **extra})

    def test_first_visit_follows_the_browser(self):
        for accept, target in [("de-DE,de;q=0.9,en;q=0.8", "/en/"), ("ja", "/en/"), ("tg,ru;q=0.5", "/tg/")]:
            with self.subTest(accept):
                self.assertRedirects(self.go(accept), target)
        for accept in ("ru-RU,ru;q=0.9", "uz,en;q=0.5", "", "*"):
            with self.subTest(accept):
                self.assertEqual(self.go(accept).status_code, 200)

    def test_choice_is_never_overridden(self):
        self.assertEqual(self.go("en", referer="http://testserver/places/").status_code, 200)
        self.client.post("/i18n/setlang/", {"language": "ru", "next": "/en/"})
        self.assertEqual(self.go("en").status_code, 200)

    def test_switch_keeps_the_page(self):
        for current, language, target in [("", "en", "/en"), ("/en", "tg", "/tg"), ("/tg", "ru", "")]:
            page = self.client.get(f"{current}/places/?q=x")
            url = re.search(r'name="next" value="([^"]+)"', page.content.decode())[1]
            response = self.client.post("/i18n/setlang/", {"language": language, "next": url})
            self.assertRedirects(response, f"{target}/places/?q=x")

    def test_versions_point_at_each_other(self):
        for url in ("/plan/", "/tg/plan/"):
            page = self.client.get(url)
            for code, address in [("ru", "/plan/"), ("en", "/en/plan/"), ("tg", "/tg/plan/"), ("x-default", "/en/plan/")]:
                self.assertContains(page, f'hreflang="{code}" href="http://testserver{address}"')
            self.assertContains(page, f'<link rel="canonical" href="http://testserver{url}">')


class RoutePageTests(LanguageTestCase):
    def setUp(self):
        super().setUp()
        self.route = Route.objects.create(
            name_ru="Памир", name_en="Pamir </script>", name_tg="Помир", duration_days=2, moderation_status="published",
        )
        for day, (name, extra) in enumerate([("Озеро", {}), ("Секрет", {"moderation_status": "pending"})], start=1):
            RouteStop.objects.create(route=self.route, place=make_place(name, **extra), day=day)

    def test_page_shows_only_published_places(self):
        page = self.client.get(f"/en/routes/{self.route.pk}/")
        self.assertContains(page, "Озеро en")
        self.assertNotContains(page, "Секрет")
        self.assertRegex(page.content.decode(), r"Places[^<]*(<[^>]+>\s*)*:?\s*1\b")
        self.assertContains(self.client.get("/en/routes/"), "Pamir")
        self.assertContains(self.client.get("/sitemap.xml"), f"/tg/routes/{self.route.pk}/")

    def test_closed_places_leave_no_trace_anywhere(self):
        """Страница, API и GPX показывают одни и те же остановки."""
        def everywhere():
            return "".join(self.client.get(url).content.decode() for url in (
                f"/routes/{self.route.pk}/", f"/api/routes/{self.route.pk}/", f"/api/routes/{self.route.pk}/gpx/",
            ))
        with mock.patch.object(routing, "_get_json", side_effect=OSError):
            text = everywhere()
            self.assertIn("Озеро</name>", text)  # GPX действительно открылся
            self.assertNotIn("Секрет", text)
            self.assertEqual(self.client.get("/api/routes/").json()[0]["stops_count"], 1)
            Country.objects.update(is_active=False)
            self.assertEqual(self.client.get("/api/routes/").json(), [])
            self.assertEqual(self.client.get(f"/api/routes/{self.route.pk}/gpx/").status_code, 404)

    def test_structured_data_cannot_break_out_of_the_script(self):
        page = self.client.get(f"/en/routes/{self.route.pk}/").content.decode()
        block = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)[1]
        self.assertEqual(json.loads(block)["name"], "Pamir </script>")

    def test_unpublished_route_is_hidden(self):
        Route.objects.update(moderation_status="pending")
        self.assertEqual(self.client.get(f"/routes/{self.route.pk}/").status_code, 404)


class CollectionPageTests(LanguageTestCase):
    def test_theme_and_season_pages(self):
        for n in range(3):
            make_place(f"Зимнее {n}", category="hot_spring", recommended_seasons=["winter"] if n else ["winter", "summer"], elevation_m=1000 + n)
        page = self.client.get("/en/guide/tj/winter/")
        self.assertContains(page, "<h1 class=\"page-title\">Tajikistan in winter: where to go</h1>")
        self.assertContains(page, "1000–1002")
        self.assertContains(page, "/plan/?month=1")
        self.assertContains(self.client.get("/guide/tj/hot_spring/"), "Зимнее 2")
        listing = self.client.get("/places/").content.decode()
        self.assertIn("/guide/tj/winter/", listing)
        self.assertNotIn("/guide/tj/summer/", listing)  # одно место — ещё не подборка
        self.assertContains(self.client.get("/sitemap.xml"), "/tg/guide/tj/hot_spring/")
        for url in ("/guide/tj/summer/", "/guide/uz/winter/", "/guide/tj/nothing/"):
            self.assertEqual(self.client.get(url).status_code, 404, url)


class RegionPageTests(LanguageTestCase):
    def test_region_collects_places_routes_and_neighbours(self):
        place = make_place("Озеро", region="gbao")
        make_place("Черновик", region="gbao", moderation_status="pending")
        make_place("Крепость", region="sugd")
        route = Route.objects.create(name_ru="Памир", name_en="Pamir", name_tg="Помир", duration_days=2, moderation_status="published")
        RouteStop.objects.create(route=route, place=place, day=1)
        page = self.client.get("/en/regions/gbao/")
        self.assertContains(page, "Озеро en")
        self.assertContains(page, "/en/regions/sugd/")
        self.assertContains(page, f"/en/routes/{route.pk}/")
        self.assertContains(page, "separate permit")
        self.assertContains(page, f"must={place.pk}&amp;start=")
        self.assertNotContains(page, "Черновик")
        self.assertNotContains(page, "Крепость")
        self.assertContains(self.client.get("/sitemap.xml"), "/tg/regions/gbao/")

    def test_region_without_open_places_is_hidden(self):
        make_place(region="gbao", moderation_status="pending")
        make_place(region="sugd")
        status = lambda code: self.client.get(f"/regions/{code}/").status_code  # noqa: E731
        self.assertEqual([status(code) for code in ("sugd", "gbao", "nothing")], [200, 404, 404])
        Country.objects.update(is_active=False)
        self.assertEqual(status("sugd"), 404)


class DashboardTests(LanguageTestCase):
    def test_founder_sees_what_waits_and_weekly_numbers(self):
        place = make_place("Черновик", moderation_status="pending")
        category = BookingCategory.objects.get(code="guide")
        guide = BookingObject.objects.create(
            name_ru="Гид", name_en="Guide", name_tg="Роҳбалад", category=category, region=place.region, latitude=38, longitude=68,
        )
        for days, status in ((1, "confirmed"), (3, "new"), (8, "rejected")):
            request = BookingRequest.objects.create(booking_object=guide, tourist_name="Гость", tourist_contact="1", status=status)
            BookingRequest.objects.filter(pk=request.pk).update(created_at=timezone.now() - timedelta(days=days))
        self.assertEqual(dict(stats.weekly())["Заявки туристов"], [2, 1, 0, 0])
        self.assertEqual(dict(stats.weekly())["Из них подтверждены"], ["1 (50%)", "0 (0%)", "—", "—"])
        self.assertEqual([row[:2] for row in stats.waiting()], [("Места на проверке", 1), ("Заявки без ответа больше двух дней", 1)])
        self.client.force_login(User.objects.create_superuser("boss", password="x"))
        page = self.client.get("/admin/")
        self.assertContains(page, "Что ждёт вас")
        for _label, _count, url in stats.waiting():
            self.assertEqual(self.client.get(url).status_code, 200, url)  # неверный фильтр увёл бы на ?e=1

    def test_other_staff_do_not_see_business_numbers(self):
        self.client.force_login(User.objects.create_user("helper", password="x", is_staff=True))
        self.assertNotContains(self.client.get("/admin/"), "По неделям")


class ErrorPageTests(LanguageTestCase):
    def test_not_found_page_is_translated(self):
        self.assertContains(self.client.get("/en/no-such-page/"), "Page not found", status_code=404)

    def test_server_error_page_renders_without_context(self):
        from django.views.defaults import server_error

        response = server_error(self.client.get("/sos/").wsgi_request)
        self.assertContains(response, "/sos/", status_code=500)


class TranslationTests(SimpleTestCase):
    def test_every_string_in_templates_and_code_is_in_the_dictionary(self):
        """makemessages запускают не всегда, и новая строка остаётся на русском во всех языках."""
        root = settings.PROJECT_ROOT
        found = set()
        for path in (root / "frontend/templates").rglob("*.html"):
            for a, b in re.findall(r"""{%\s*trans\s+(?:"([^"]*)"|'([^']*)')""", path.read_text("utf-8")):
                found.add(a or b)
        for path in (root / "backend").glob("*/**/*.py"):
            if ".venv" not in path.parts and "test" not in path.name:
                for call in re.findall(r"""\b_(?:lazy)?\(\s*((?:"(?:[^"\\]|\\.)*"\s*)+)""", path.read_text("utf-8")):
                    found.add("".join(re.findall(r'"((?:[^"\\]|\\.)*)"', call)))
        self.assertGreater(len(found), 300)
        for language in ("en", "tg"):
            with (root / "frontend/locale" / language / "LC_MESSAGES/django.mo").open("rb") as file:
                known = {key if isinstance(key, str) else key[0] for key in gettext.GNUTranslations(file)._catalog}
            self.assertEqual(sorted(found - known - {""}), [], language)

    def test_every_string_is_translated(self):
        """Новая строка без перевода показалась бы туристу по-русски."""
        for language in ("en", "tg"):
            text = (settings.PROJECT_ROOT / "frontend/locale" / language / "LC_MESSAGES/django.po").read_text("utf-8")
            entries = re.split(r"\n\n", text)[1:]
            missing = [e for e in entries if re.search(r'msgstr(\[\d\])? ""(?!\n")', e) or ", fuzzy" in e]
            self.assertEqual(missing, [], language)
