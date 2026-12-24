import json
import shutil
import tempfile
from importlib import import_module
from io import BytesIO, StringIO
from unittest import mock

from django.apps import apps
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.html import escape
from PIL import Image

from kuhiston import routing
from kuhiston.testing import LanguageTestCase, make_place
from users.models import User

from .management.commands import seed_photos
from .management.commands.seed_tajikistan import NEAR_BORDER
from .models import City, Country, Place, PlaceCategory, PlacePhoto, Region, Review

MEDIA = tempfile.mkdtemp(prefix="test-media-")


def tearDownModule():
    shutil.rmtree(MEDIA, ignore_errors=True)


@override_settings(MEDIA_ROOT=MEDIA)
class VolunteerPlaceAddTests(TestCase):
    def setUp(self):
        self.category = PlaceCategory.objects.create(
            code="historical", name_ru="Историческое", name_en="Historical", name_tg="Таърихӣ"
        )
        self.region = Region.objects.create(
            code="sugd", name_ru="Согд", name_en="Sughd", name_tg="Суғд", country=Country.objects.get(code="tj")
        )
        self.volunteer = User.objects.create_user(
            username="test-volunteer", password="safe-pass-123", volunteer=True
        )
        self.tourist = User.objects.create_user(
            username="test-tourist", password="safe-pass-123", role=User.Role.TOURIST
        )

    def payload(self):
        return {
            "name": "Тестовая крепость", "description": "Историческое место для проверки формы.",
            "category": self.category.pk, "region": self.region.pk,
            "latitude": "39.500000", "longitude": "67.600000",
            "opening_hours": "09:00–18:00", "entrance_fee": "25.00",
            "access_difficulty": Place.AccessDifficulty.EASY_WALK,
            "recommended_seasons": ["spring", "autumn"],
        }

    def test_only_volunteer_can_open_form(self):
        url = reverse("places:volunteer_place_add")
        response = self.client.get(url)
        self.assertRedirects(response, f"/users/login/?next={url}")
        self.client.login(username="test-tourist", password="safe-pass-123")
        self.assertRedirects(self.client.get(url), reverse("places:volunteers"))
        self.assertRedirects(self.client.post(reverse("places:volunteers")), url)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_volunteer_submission_creates_pending_place_with_photo(self):
        self.client.login(username="test-volunteer", password="safe-pass-123")
        photo = SimpleUploadedFile(
            "fortress.gif",
            b"GIF87a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;",
            content_type="image/gif",
        )
        response = self.client.post(reverse("places:volunteer_place_add"), {**self.payload(), "photos": photo})
        self.assertRedirects(response, reverse("places:volunteer_place_add"))
        place = Place.objects.get(name_ru="Тестовая крепость")
        self.assertEqual(place.added_by, self.volunteer)
        self.assertEqual(place.moderation_status, Place.ModerationStatus.PENDING)
        self.assertEqual(place.photos.count(), 1)
        self.assertEqual(place.recommended_seasons, ["spring", "autumn"])

    def test_volunteer_reads_the_answer_and_corrects_the_place(self):
        self.client.login(username="test-volunteer", password="safe-pass-123")
        self.client.post(reverse("places:volunteer_place_add"), self.payload())
        place = Place.objects.get()
        Place.objects.update(moderation_status="rejected", moderation_note="Уточните точку")
        url = reverse("places:volunteer_place_edit", args=[place.pk])
        self.assertContains(self.client.get(url), "Уточните точку")
        self.client.post(url, {**self.payload(), "name": "Крепость у моста"})
        place.refresh_from_db()
        self.assertEqual((place.name_ru, place.moderation_status), ("Крепость у моста", "pending"))
        Place.objects.update(moderation_status="published")
        self.assertEqual(self.client.post(url, self.payload()).status_code, 404)
        self.assertContains(self.client.post(reverse("places:volunteer_place_add"), self.payload(), follow=True), "Совсем рядом уже есть")
        other = User.objects.create_user("other", password="x", volunteer=True)
        Place.objects.update(moderation_status="pending")
        self.client.force_login(other)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_ten_places_wait_at_most_but_the_list_stays(self):
        self.client.login(username="test-volunteer", password="safe-pass-123")
        with mock.patch("places.views.MAX_PENDING_PLACES", 1):
            url = reverse("places:volunteer_place_add")
            self.client.post(url, self.payload())
            rejected = make_place("Отклонено", added_by=self.volunteer, moderation_status="rejected")
            self.client.post(url, self.payload())
            self.client.post(reverse("places:volunteer_place_edit", args=[rejected.pk]), self.payload())
            self.assertEqual(Place.objects.filter(moderation_status="pending").count(), 1)
            self.assertContains(self.client.get(url), "Тестовая крепость")

    def test_forbidden_content_is_not_published(self):
        self.client.login(username="test-volunteer", password="safe-pass-123")
        payload = self.payload()
        payload["name"] = "Обманная крепость"
        self.client.post(reverse("places:volunteer_place_add"), payload)
        place = Place.objects.get(name_ru="Обманная крепость")
        self.assertEqual(place.moderation_status, Place.ModerationStatus.REJECTED)

    def test_pending_submission_is_not_available_in_tourist_api(self):
        self.client.login(username="test-volunteer", password="safe-pass-123")
        self.client.post(reverse("places:volunteer_place_add"), self.payload())
        place = Place.objects.get(name_ru="Тестовая крепость")
        self.client.logout()
        self.assertEqual(self.client.get(f"/api/places/{place.pk}/").status_code, 404)


@override_settings(MEDIA_ROOT=MEDIA)
class PhotoTests(TestCase):
    def test_photo_is_resized_rotated_and_loses_metadata(self):
        """EXIF хранит координаты съёмки — чужие снимки публикуем без него."""
        exif = Image.Exif()
        exif[0x0112] = 6  # повёрнуто на 90°
        exif[0x010F] = "Camera"
        buffer = BytesIO()
        Image.new("RGB", (3000, 1500), "green").save(buffer, "JPEG", exif=exif)
        photo = PlacePhoto.objects.create(
            place=make_place(), image=SimpleUploadedFile("big.jpg", buffer.getvalue(), "image/jpeg"),
        )
        with Image.open(photo.image.path) as saved:
            self.assertEqual(saved.size, (800, 1600))
            self.assertFalse(dict(saved.getexif()))
        with Image.open(photo.thumb.path) as small:
            self.assertEqual(small.size, (320, 640))
            self.assertFalse(dict(small.getexif()))
        self.assertContains(self.client.get("/places/"), photo.thumb.url)  # каталог не грузит полный снимок
        self.assertNotContains(self.client.get("/places/"), photo.image.url)


class ApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.near = make_place("Ближнее", 38.5, 68.8)
        self.far = make_place("Дальнее", 40.0, 70.0)

    def test_places_sorted_by_distance(self):
        data = self.client.get("/api/places/", {"lat": "39.9", "lng": "70"}).json()
        self.assertEqual([p["id"] for p in data], [self.far.pk, self.near.pk])

    def test_bad_coordinates_are_client_errors(self):
        for url in ["/api/places/", f"/api/places/{self.near.pk}/", "/api/route/simple/", "/api/route/navigation/"]:
            for lat in ["abc", "nan", "999"]:
                with self.subTest(url=url, lat=lat):
                    response = self.client.get(url, {"lat": lat, "lng": "68", "start_lat": lat, "start_lng": "68"})
                    self.assertEqual(response.status_code, 400)

    def test_list_query_count_does_not_grow(self):
        with self.assertNumQueries(1):
            self.client.get("/api/places/")

    def test_route_path_survives_network_failure(self):
        with mock.patch.object(routing, "_get_json", side_effect=OSError):
            response = self.client.get("/api/route/path/", {"points": "38.5,68.8;40,70"})
        self.assertEqual(response.json()["source"], "fallback")
        self.assertEqual(self.client.get("/api/route/path/", {"points": "38.5,68.8"}).status_code, 400)


class CatalogueTests(TestCase):
    def setUp(self):
        self.lake = make_place("Озеро Искандеркуль", category="nature", recommended_seasons=["summer"])
        self.fort = make_place("Крепость Гиссар")
        self.draft = make_place("Черновик", moderation_status="pending")

    def found(self, **params):
        return {p.pk for p in self.client.get("/places/", params).context["page"]}

    def test_search_ignores_case_in_cyrillic(self):
        """SQLite не умеет сравнивать кириллицу без учёта регистра."""
        self.assertEqual(self.found(q="ИСКАНДЕР"), {self.lake.pk})
        self.assertEqual(self.found(q="гиссар en"), {self.fort.pk})

    def test_filters(self):
        self.assertEqual(self.found(category="nature"), {self.lake.pk})
        self.assertEqual(self.found(), {self.lake.pk, self.fort.pk})
        self.assertEqual(self.found(page="abc"), {self.lake.pk, self.fort.pk})

    def test_draft_page_is_hidden(self):
        self.assertEqual(self.client.get(self.draft.get_absolute_url()).status_code, 404)

    def test_user_text_is_escaped(self):
        author = User.objects.create_user("author", password="x")
        Review.objects.create(place=self.lake, author=author, rating=5, text="<script>alert(1)</script>")
        page = self.client.get(self.lake.get_absolute_url())
        self.assertNotContains(page, "<script>alert(1)")


class ModerationAdminTests(TestCase):
    def test_volunteer_with_admin_access_cannot_publish(self):
        from django.contrib.auth.models import Permission

        volunteer = User.objects.create_user("v", password="x", volunteer=True, is_staff=True)
        volunteer.user_permissions.set(Permission.objects.filter(content_type__app_label="places"))
        place = make_place(moderation_status="pending")
        self.client.force_login(volunteer)
        page = self.client.get(f"/admin/places/place/{place.pk}/change/")
        self.assertNotContains(page, 'name="moderation_status"')
        self.assertNotContains(self.client.get("/admin/places/place/"), "form-0-moderation_status")
        self.client.force_login(User.objects.create_superuser("boss", password="x"))
        self.assertContains(self.client.get(f"/admin/places/place/{place.pk}/change/"), 'name="moderation_status"')


class SeasonMigrationTests(TestCase):
    def test_words_become_codes_and_back(self):
        migration = import_module("places.migrations.0005_season_codes")
        place = make_place(recommended_seasons=["весна", "Осень"])
        migration.forwards(apps, None)
        place.refresh_from_db()
        self.assertEqual(place.recommended_seasons, ["spring", "autumn"])
        migration.backwards(apps, None)
        place.refresh_from_db()
        self.assertEqual(place.recommended_seasons, ["весна", "осень"])


@override_settings(MEDIA_ROOT=MEDIA)
class FreePhotoTests(TestCase):
    def test_photos_are_credited_and_do_not_replace_own_ones(self):
        entry = json.loads((seed_photos.SOURCE / "credits.json").read_text("utf-8"))[0]
        place = make_place(entry["place"])
        for _ in range(2):
            call_command("seed_photos", stdout=StringIO())
        photo = place.photos.first()
        self.assertTrue(photo.image.storage.exists(photo.image.name))
        self.assertLess(photo.thumb.size, photo.image.size / 2)
        self.assertEqual(place.photos.count(), place.photos.values("image").distinct().count())
        page = self.client.get(place.get_absolute_url())
        self.assertContains(page, escape(entry["source_url"]))
        self.assertContains(page, entry["license"])

    def test_every_file_has_a_free_license_and_a_source(self):
        credits = json.loads((seed_photos.SOURCE / "credits.json").read_text("utf-8"))
        self.assertEqual({c["file"] for c in credits}, {f.name for f in seed_photos.SOURCE.glob("*.jpg")})
        for credit in credits:
            with self.subTest(credit["file"]):
                self.assertRegex(credit["license"], r"^(CC0|CC BY(-SA)? \d|Public domain)")
                self.assertTrue(credit["source_url"].startswith("https://commons.wikimedia.org/"))
                self.assertTrue(credit["author"] or credit["license"] in {"CC0", "Public domain"})

    def test_own_photo_wins(self):
        entry = json.loads((seed_photos.SOURCE / "credits.json").read_text("utf-8"))[0]
        place = make_place(entry["place"])
        PlacePhoto.objects.create(place=place, image="places/own.jpg")
        call_command("seed_photos", stdout=StringIO())
        self.assertEqual(place.photos.count(), 1)


class SeedTests(TestCase):
    def test_new_place_near_the_border_is_marked_by_itself(self):
        self.assertTrue(make_place(lat=37.04, lng=72.68, region="gbao").near_border)
        self.assertFalse(make_place("Хорог далеко", lat=38.17, lng=73.96, region="gbao").near_border)

    def test_border_places_are_marked(self):
        """Опечатка в названии оставила бы туриста без предупреждения о минах."""
        call_command("seed_tajikistan", stdout=StringIO())
        marked = set(Place.objects.filter(near_border=True).values_list("name_ru", flat=True))
        self.assertEqual(marked, set(NEAR_BORDER))


class CountryTests(TestCase):
    """Новую страну наполняют заранее и открывают одной галочкой."""

    def setUp(self):
        self.addCleanup(cache.clear)
        cache.clear()
        self.uzbekistan = Country.objects.create(
            code="uz", name_ru="Узбекистан", name_en="Uzbekistan", name_tg="Ӯзбекистон",
            currency_ru="сум", currency_en="som", currency_tg="сӯм", phone_prefix="+998",
            emergency_phone="112", ambulance_phone="103", police_phone="102", fire_phone="101",
        )
        City.objects.create(
            code="samarkand", country=self.uzbekistan, name_ru="Самарканд", name_en="Samarkand", name_tg="Самарқанд",
            latitude=39.6547, longitude=66.9758,
        )
        self.home_place = make_place("Гиссар", 38.48, 68.59)
        self.place = make_place("Регистан", 39.6547, 66.9758, region="samarkand", country="uz", entrance_fee=5000)

    def open_country(self):
        Country.objects.update(is_active=True)

    def test_closed_country_is_invisible(self):
        for url in ("/places/", "/plan/", "/sos/", "/sitemap.xml", "/api/places/", "/api/offline/regions/"):
            with self.subTest(url):
                page = self.client.get(url).content.decode()
                self.assertNotRegex(page, "Регистан|Узбекистан|Самарканд|samarkand")
        self.assertEqual(self.client.get(self.place.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get("/api/plan/?start=samarkand").status_code, 400)

    def test_open_country_has_its_own_currency_and_filter(self):
        self.open_country()
        self.assertContains(self.client.get(self.place.get_absolute_url()), "5000 сум")
        page = self.client.get("/places/?country=uz")
        self.assertContains(page, "Узбекистан: что посмотреть")
        self.assertNotContains(page, "Гиссар")
        self.assertContains(self.client.get("/plan/"), '<optgroup label="Узбекистан">')

    def test_trip_does_not_cross_the_border(self):
        self.open_country()
        with mock.patch("kuhiston.routing._get_json", side_effect=OSError):
            for start, expected in [("samarkand", self.place), ("39.7,67.0", self.place), ("dushanbe", self.home_place)]:
                with self.subTest(start):
                    plan = self.client.get(f"/api/plan/?start={start}&days=5").json()
                    self.assertEqual(plan["order"], [expected.pk])

    def test_uzbekistan_starter_set(self):
        call_command("seed_tajikistan", stdout=StringIO())
        for _ in range(2):  # повторный запуск ничего не дублирует и не открывает страну
            call_command("seed_uzbekistan", stdout=StringIO())
        self.assertFalse(Country.objects.get(code="uz").is_active)
        self.assertEqual(Place.objects.filter(region__code__startswith="uz-").count(), 16)
        self.assertNotContains(self.client.get("/routes/"), "Хива")
        self.open_country()
        self.assertContains(self.client.get("/routes/"), "Бухара и Хива")


class FirstTripTests(LanguageTestCase):
    def test_trip_is_shown_only_when_all_places_exist(self):
        make_place("Озеро Искандеркуль", 39.07, 68.37)
        self.assertNotContains(self.client.get("/start/"), "Горные озёра за 4 дня")
        for name in ("Древний Пенджикент", "Семь озёр (Маргузорские озёра)"):
            make_place(name, 39.4, 67.6)
        response = self.client.get("/start/")
        self.assertContains(response, "Горные озёра за 4 дня")
        self.assertNotContains(response, "Памир за 12 дней")
