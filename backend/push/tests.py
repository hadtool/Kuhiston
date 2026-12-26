import base64
import json
from datetime import timedelta
from unittest import mock
from urllib.error import HTTPError

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.db.models import F
from django.test import Client, SimpleTestCase
from django.urls import reverse
from django.utils import timezone

from chat import service as chat
from chat.notify import notify_message
from kuhiston.testing import LanguageTestCase
from users.models import User

from . import service
from .kinds import KINDS
from .models import Device, News

PHONE = "https://fcm.googleapis.com/fcm/send/abc"


def unpack(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class SignatureTests(SimpleTestCase):
    def test_only_real_push_services(self):
        good = [PHONE, "https://updates.push.services.mozilla.com/wpush/v2/x", "https://web.push.apple.com/Q", "https://db5p.notify.windows.com/w/?t=1"]
        bad = [
            "", "http://fcm.googleapis.com/x", "https://127.0.0.1/", "https://evil.example/fcm.googleapis.com", "https://fcm.googleapis.com.evil.example/",
            "https://evilpush.apple.com/", "https://fcm.googleapis.com:8443/", "https://a@fcm.googleapis.com/", "https://fcm.googleapis.com@evil.example/", "https://[::1", "file:///etc/passwd",
        ]
        self.assertEqual([service.is_push_service(url) for url in good + bad], [True] * len(good) + [False] * len(bad))

    def test_signature_is_valid(self):
        with self.settings(SITE_DOMAIN="kuh.example"):
            header = service._authorization("https://web.push.apple.com/secret-part")
        token, key = header.removeprefix("vapid t=").split(", k=")
        head, body, signature = token.split(".")
        claims, raw = json.loads(unpack(body)), unpack(signature)
        self.assertEqual((claims["aud"], claims["sub"]), ("https://web.push.apple.com", "https://kuh.example"))
        self.assertNotIn("secret-part", str(claims))
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unpack(key))
        der = encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:]))
        public.verify(der, f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))

    def test_key_belongs_to_the_server_key(self):
        first = service.public_key()
        self.assertEqual((first, len(unpack(first))), (service.public_key(), 65))
        with self.settings(SECRET_KEY="another"):
            self.assertNotEqual(service.public_key(), first)


class DeviceTests(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user("guest", password="safe-pass-123", language="en")
        self.other = User.objects.create_user("other", password="safe-pass-123")
        self.client.force_login(self.user)
        # Вместо пула потоков — сразу, вместо сети — список.
        self.sent, self.answer = [], None
        for target, value in [("push.service.connection", mock.Mock()), ("push.service._pool.submit", lambda work, *args: work(*args)), ("push.service._opener.open", self.open)]:
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)

    def open(self, request, timeout):
        self.sent.append(request)
        if self.answer:
            raise self.answer
        return mock.MagicMock()

    def save(self, endpoint=PHONE, client=None):
        return (client or self.client).post(reverse("push:save"), {"endpoint": endpoint}).status_code

    def tell(self, kind="message", user=None):
        with self.captureOnCommitCallbacks(execute=True):
            service.tell(user or self.user, kind)

    def latest(self, client=None):
        return (client or self.client).get(reverse("push:latest")).json()["news"]

    def test_two_events_while_offline(self):
        self.save()
        for kind in ["message", "ride", "message"]:
            self.tell(kind)
        news = self.latest()
        self.assertEqual([item["tag"] for item in news], ["ride", "message"])  # последнее — в конце
        self.assertLess(news[0]["at"], news[1]["at"])

    def test_closed_session_gets_nothing(self):
        for number, close in enumerate([
            lambda: Session.objects.update(expire_date=timezone.now() - timedelta(minutes=1)),
            lambda: Session.objects.all().delete(),
            lambda: User.objects.filter(pk=self.user.pk).update(session_epoch=F("session_epoch") + 1),
        ]):
            self.user.refresh_from_db()
            self.client.force_login(self.user)
            self.save()
            close()
            self.tell()
            self.assertEqual((self.sent, Device.objects.count()), ([], 0), number)

    def test_signal_is_empty(self):
        self.assertEqual(self.save(), 200)
        self.tell()
        self.assertEqual((self.sent[0].full_url, self.sent[0].data), (PHONE, b""))
        news = self.latest()[0]
        self.assertEqual((news["title"], news["url"]), ("You have a new message", "/en/chat/"))

    def test_strangers(self):
        self.assertEqual(self.save("https://127.0.0.1:5432/"), 400)
        self.assertEqual(self.save(client=Client()), 401)
        News.objects.create(user=self.user, kind="message")
        self.assertEqual(self.latest(Client())[0]["title"], "Есть новости")

    def test_phone_that_is_gone_is_forgotten(self):
        self.save()
        for code, left in [(500, 1), (410, 0)]:
            self.answer = HTTPError(PHONE, code, "", {}, None)
            self.tell()
            self.assertEqual(Device.objects.count(), left)

    def test_logout_stops_notifications(self):
        self.save()
        self.client.post(reverse("users:logout"))
        self.assertFalse(Device.objects.exists())

    def test_next_person_on_the_same_phone(self):
        self.save()
        second = Client()
        second.force_login(self.other)
        self.save(client=second)
        self.tell()
        self.assertEqual((self.sent, Device.objects.get().user), ([], self.other))

    def test_leaving_other_devices(self):
        self.save()
        second = Client()
        second.force_login(self.user)
        self.save(PHONE + "2", second)
        self.client.post(reverse("users:logout_others"))
        self.assertEqual(Device.objects.get().endpoint, PHONE)
        self.client.post(reverse("users:logout"))  # номер сессии сменился, но телефон за ней остался
        self.assertFalse(Device.objects.exists())

    def test_five_phones_at_most(self):
        for number in range(7):
            self.save(f"{PHONE}{number}")
        self.assertEqual(Device.objects.count(), 5)

    def test_message_reaches_a_person_without_email(self):
        self.save()
        message = chat.start(self.other, self.user, "place", "Привет")
        with self.captureOnCommitCallbacks(execute=True):
            notify_message(message, lambda *args: "")
            notify_message(message, lambda *args: "")
        self.assertEqual(len(self.sent), 1)  # пока не прочитал, второй раз не тревожим

    def test_every_kind_opens(self):
        for kind in KINDS:
            self.tell(kind) if self.save() == 200 else None
            url = self.latest()[-1]["url"]
            self.assertIn(self.client.get(url).status_code, {200, 302}, kind)
