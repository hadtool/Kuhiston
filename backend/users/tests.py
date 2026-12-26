import re

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from .models import User


class PasswordResetTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.addCleanup(translation.deactivate)
        self.user = User.objects.create_user("host", email="host@example.com", password="old-pass-123", language="en")

    def ask(self, **extra):
        return self.client.post(reverse("users:password_reset"), {"email": "host@example.com"}, **extra)

    def test_link_from_the_letter_changes_the_password(self):
        self.assertRedirects(self.ask(), reverse("users:login"))
        link = re.search(r"http://testserver(/en/\S+)", mail.outbox[0].body)[1]
        page = self.client.get(link, follow=True)
        new = {"new_password1": "brand-new-pass-9", "new_password2": "brand-new-pass-9"}
        self.assertRedirects(self.client.post(page.request["PATH_INFO"], new), "/en/users/login/")
        self.assertTrue(self.client.login(username="host", password="brand-new-pass-9"))
        self.client.logout()
        self.assertContains(self.client.get(link, follow=True), "Request a new one")

    def test_page_does_not_reveal_who_is_registered(self):
        known = self.ask()
        unknown = self.client.post(reverse("users:password_reset"), {"email": "nobody@example.com"})
        self.assertEqual((known.status_code, known.url), (unknown.status_code, unknown.url))
        self.assertEqual(len(mail.outbox), 1)

    def test_open_session_is_not_enough_to_change_email(self):
        self.client.force_login(self.user)
        url = reverse("users:email")
        self.client.post(url, {"email": "thief@example.com"})
        self.client.post(url, {"email": "thief@example.com", "password": "guess"})
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "host@example.com")
        self.client.post(url, {"email": "new@example.com", "password": "old-pass-123"})
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "new@example.com")

    def test_one_letter_for_all_accounts_of_the_address(self):
        User.objects.create_user("second", email="host@example.com", password="x")
        self.ask()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].body.count("/users/password/"), 2)

    def test_letters_are_limited(self):
        for _ in range(5):
            self.ask()
        self.assertEqual(len(mail.outbox), 3)

    @override_settings(SITE_DOMAIN="kuh.example", ALLOWED_HOSTS=["*"])
    def test_forged_host_does_not_get_into_the_letter(self):
        self.ask(headers={"host": "evil.example"})
        self.assertIn("http://kuh.example/", mail.outbox[0].body)
        self.assertNotIn("evil", mail.outbox[0].body)

    @override_settings(EMAIL_READY=False)
    def test_hidden_without_mail(self):
        self.assertEqual(self.client.get(reverse("users:password_reset")).status_code, 404)
        self.assertNotContains(self.client.get(reverse("users:login")), "/users/password/")


class LoginTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user("guest", password="safe-pass-123")
        self.data = {"username": "guest", "password": "safe-pass-123"}

    def test_returns_to_requested_page(self):
        response = self.client.post(reverse("users:login"), {**self.data, "next": "/plan/?days=5"})
        self.assertRedirects(response, "/plan/?days=5")

    def test_does_not_redirect_to_other_sites(self):
        for url in ["https://evil.example/", "//evil.example", "javascript:alert(1)"]:
            with self.subTest(url=url):
                response = self.client.post(f"{reverse('users:login')}?next={url}", self.data)
                self.assertRedirects(response, "/")
                self.client.logout()

    def test_password_guessing_is_limited(self):
        User.objects.filter(username=self.data["username"]).update(is_staff=True, is_superuser=True)
        url = reverse("users:login")
        for _ in range(10):
            self.client.post(url, {**self.data, "password": "wrong"})
        self.assertEqual(self.client.post(url, self.data).status_code, 200)  # даже верный пароль не пускает
        self.assertNotIn("_auth_user_id", self.client.session)
        # С другого адреса владелец аккаунта по-прежнему входит.
        other = self.client.post(url, self.data, REMOTE_ADDR="10.0.0.9", HTTP_X_FORWARDED_FOR="10.0.0.9")
        self.assertEqual(other.status_code, 302)
        # У админки своей формы пароля нет: перебирать через неё нечего.
        self.client.logout()
        self.assertEqual(self.client.post("/admin/login/", self.data).url, f"{url}?next=/admin/")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_needs_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("users:logout")).status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)
        self.client.post(reverse("users:logout"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_signup_leads_to_the_chosen_first_step(self):
        steps = {"volunteer": "places:volunteer_place_add", "business": "booking:object_add", "agency": "tours:agency_edit", "host": "hosting:edit"}
        for purpose, target in steps.items():
            self.client.logout()
            response = self.client.post(reverse("users:signup"), {
                "username": purpose, "password1": "long-pass-42", "password2": "long-pass-42", "purpose": purpose,
                "is_staff": "on", "is_superuser": "on",
            })
            self.assertRedirects(response, reverse(target))
            user = User.objects.get(username=purpose)
            self.assertEqual((user.is_volunteer(), user.is_staff, user.is_superuser), (purpose == "volunteer", False, False))

    def test_signup_logs_in_as_tourist(self):
        self.client.post(reverse("users:signup"), {
            "username": "new-user", "email": "a@example.com", "role": "admin",
            "password1": "Xy7-long-pass", "password2": "Xy7-long-pass",
        })
        self.assertEqual(User.objects.get(username="new-user").role, User.Role.TOURIST)
