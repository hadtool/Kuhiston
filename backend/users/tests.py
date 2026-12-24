from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from .models import User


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
        for url in (reverse("users:login"), "/admin/login/"):
            with self.subTest(url):
                cache.clear()
                for _ in range(10):
                    self.client.post(url, {**self.data, "password": "wrong"})
                self.assertEqual(self.client.post(url, self.data).status_code, 200)  # даже верный пароль не пускает
                self.assertNotIn("_auth_user_id", self.client.session)
                # С другого адреса владелец аккаунта по-прежнему входит.
                other = self.client.post(url, self.data, REMOTE_ADDR="10.0.0.9", HTTP_X_FORWARDED_FOR="10.0.0.9")
                self.assertEqual(other.status_code, 302)
                self.client.logout()

    def test_logout_needs_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("users:logout")).status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)
        self.client.post(reverse("users:logout"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_signup_logs_in_as_tourist(self):
        self.client.post(reverse("users:signup"), {
            "username": "new-user", "email": "a@example.com", "role": "admin",
            "password1": "Xy7-long-pass", "password2": "Xy7-long-pass",
        })
        self.assertEqual(User.objects.get(username="new-user").role, User.Role.TOURIST)
