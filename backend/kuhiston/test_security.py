import re
from io import BytesIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import reverse
from PIL import Image, UnidentifiedImageError

from booking.models import BookingCategory, BookingObject, BookingRequest
from chat.forms import MessageForm
from places.images import MAX_PIXELS, MAX_UPLOAD
from users.models import User

from .security import BodyLimitMiddleware, ClientAddressMiddleware
from .testing import LanguageTestCase, make_place

TEMPLATES = Path(settings.PROJECT_ROOT) / "frontend" / "templates"


def picture(kind, size=(20, 20)):
    buffer = BytesIO()
    Image.new("RGB", size, "green").save(buffer, kind)
    return SimpleUploadedFile(f"photo.{kind.lower()}", buffer.getvalue(), content_type=f"image/{kind.lower()}")


class AddressTests(SimpleTestCase):
    def address(self, **headers):
        request = RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", **headers)
        ClientAddressMiddleware(lambda _request: None)(request)
        return request.META["REMOTE_ADDR"]

    def test_forged_headers_do_not_change_the_address(self):
        forged = {"HTTP_X_FORWARDED_FOR": "1.1.1.1, 172.70.0.1", "HTTP_CF_CONNECTING_IP": "5.5.5.5"}
        with self.settings(BEHIND_CLOUDFLARE=True, DEBUG=False):
            self.assertEqual(self.address(**forged), "5.5.5.5")
        with self.settings(BEHIND_CLOUDFLARE=False, DEBUG=False):
            self.assertEqual(self.address(**forged), "172.70.0.1")
        with self.settings(BEHIND_CLOUDFLARE=False, DEBUG=True):
            self.assertEqual(self.address(**forged), "10.0.0.1")


class HeaderTests(LanguageTestCase):
    def test_policy_on_every_page(self):
        for url in ["/", "/en/plan/", "/users/login/", "/sw.js", "/api/places/", "/no-such-page/"]:
            with self.subTest(url):
                response = self.client.get(url)
                policy = response["Content-Security-Policy"]
                script = re.search(r"script-src ([^;]+)", policy)[1]
                self.assertNotIn("unsafe", script)
                self.assertIn("frame-ancestors 'none'", policy)
                self.assertIn("camera=()", response["Permissions-Policy"])
                self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_templates_have_no_inline_scripts(self):
        """Политика их не выполнит, и кнопка молча перестанет работать."""
        for path in TEMPLATES.rglob("*.html"):
            text = path.read_text()
            with self.subTest(path.name):
                self.assertFalse(re.findall(r"<[^>{]+\son[a-z]+=", text))
                self.assertFalse([tag for tag in re.findall(r"<script[^>]*>", text) if "src=" not in tag and "json" not in tag])
                self.assertNotIn("javascript:", text)

    def test_scripts_do_not_write_inline_handlers(self):
        for path in (TEMPLATES.parent / "static" / "js").glob("*.js"):
            self.assertFalse(re.findall(r"<[^>\n]*\son[a-z]+=", path.read_text()), path.name)

    def test_foreign_scripts_are_signed(self):
        for path in TEMPLATES.rglob("*.html"):
            for tag in re.findall(r"<(?:script|link)[^>]*https://cdn[^>]*>", path.read_text()):
                self.assertIn('integrity="sha384-', tag, path.name)

    def test_huge_body_is_refused_unread(self):
        limit = BodyLimitMiddleware(lambda _request: HttpResponse("ok"))
        def ask(size, cookie=False):
            request = RequestFactory().post("/", CONTENT_LENGTH=size)
            if cookie:
                request.COOKIES[settings.SESSION_COOKIE_NAME] = "x"
            return limit(request).status_code
        self.assertEqual([ask(500), ask(5_000_000), ask(5_000_000, True), ask(200_000_000, True), ask("abc")], [200, 413, 200, 413, 200])


class PictureTests(SimpleTestCase):
    def test_only_usual_formats(self):
        for kind in ["JPEG", "PNG", "WEBP"]:
            self.assertTrue(MessageForm({}, {"photo": picture(kind)}).is_valid(), kind)
        buffer = BytesIO()
        Image.new("P", (9, 9)).save(buffer, "GIF")
        self.assertFalse(MessageForm({}, {"photo": SimpleUploadedFile("a.jpg", buffer.getvalue())}).is_valid())
        for start in [b"II*\x00", b"8BPS\x00\x01", b"%!PS-Adobe", b"BM"]:
            with self.assertRaises(UnidentifiedImageError):
                Image.open(BytesIO(start + b"\x00" * 200))

    def test_heavy_file(self):
        heavy = picture("JPEG")
        heavy.file.write(b"\x00" * MAX_UPLOAD)
        heavy.size = MAX_UPLOAD + 1
        self.assertFalse(MessageForm({}, {"photo": heavy}).is_valid())

    def test_picture_that_unpacks_into_gigabytes(self):
        self.assertEqual(Image.MAX_IMAGE_PIXELS, MAX_PIXELS)
        small = picture("PNG", (30, 30))
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 100):
            self.assertFalse(MessageForm({}, {"photo": small}).is_valid())


class AbuseTests(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.guest = User.objects.create_user("guest", password="x")
        place = make_place()
        self.object = BookingObject.objects.create(
            name_ru="Дом", name_en="House", name_tg="Хона", category=BookingCategory.objects.first(), region=place.region,
            latitude=38.5, longitude=68.8, email="owner@example.com",
            owner=User.objects.create_user("owner", password="x"), moderation_status="published",
        )
        self.client.force_login(self.guest)

    def book(self, number=1, **extra):
        return self.client.post(self.object.get_absolute_url(), {
            "tourist_name": f"Гость {number}", "tourist_contact": "@tourist", "guests": 1, "notes": "",
        }, **extra)

    @override_settings(SITE_DOMAIN="kuh.example", ALLOWED_HOSTS=["*"])
    def test_letter_leads_to_our_site(self):
        self.book(headers={"host": "evil.example"})
        self.assertIn("http://kuh.example/", mail.outbox[0].body)
        self.assertNotIn("evil", mail.outbox[0].body)

    def test_booking_requests_are_limited(self):
        for number in range(17):
            self.book(number)
        self.assertEqual(BookingRequest.objects.count(), 15)

    def test_gpx_is_limited(self):
        codes = [self.client.get(reverse("trips:plan_gpx"), {"start": "nowhere"}).status_code for _ in range(12)]
        self.assertEqual(codes, [400] * 10 + [429] * 2)
