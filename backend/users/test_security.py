import re
import time
from unittest import mock

from django.contrib.auth.models import Permission
from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import Client, override_settings
from django.urls import reverse

from kuhiston.testing import LanguageTestCase

from . import second_factor
from .models import SecondFactor, User

PASSWORD = "safe-pass-123"


class AccountCase(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user("guest", email="guest@example.com", password=PASSWORD)

    def enable(self, user=None):
        """Включает вход с кодом и возвращает (salt, запасные коды)."""
        salt = second_factor.new_salt()
        return salt, second_factor.enable(user or self.user, salt, 0)

    def code(self, salt, shift=0):
        return second_factor.code_at(salt, int(time.time()) // second_factor.STEP + shift)

    def log_in(self, client=None, password=PASSWORD, **data):
        return (client or self.client).post(reverse("users:login"), {"username": "guest", "password": password, **data})

    def is_inside(self, client=None):
        return "_auth_user_id" in (client or self.client).session


class CodeTests(AccountCase):
    def test_same_codes_as_other_apps(self):
        """Контрольные значения из RFC 6238 (SHA-1), последние шесть цифр."""
        with mock.patch.object(second_factor, "secret_for", return_value=b"12345678901234567890"):
            for moment, code in [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (20000000000, "353130")]:
                self.assertEqual(second_factor.code_at("", moment // 30), code)

    def test_password_alone_does_not_log_in(self):
        salt, _codes = self.enable()
        response = self.log_in(next="/plan/?days=5")
        self.assertIn(reverse("users:code"), response.url)
        self.assertFalse(self.is_inside())
        self.assertEqual(self.client.get(reverse("users:security")).status_code, 302)
        self.client.post(response.url, {"code": "000000" if self.code(salt) != "000000" else "111111"})
        self.assertFalse(self.is_inside())
        page = self.client.post(response.url, {"code": self.code(salt), "next": "/plan/?days=5"})
        self.assertRedirects(page, "/plan/?days=5")
        self.assertTrue(self.is_inside())

    def test_code_works_once(self):
        salt, codes = self.enable()
        code = self.code(salt)
        self.assertTrue(second_factor.check(self.user, code))
        self.assertFalse(second_factor.check(self.user, code))
        self.assertTrue(second_factor.check(self.user, codes[0].upper()))
        self.assertFalse(second_factor.check(self.user, codes[0]))
        self.assertTrue(second_factor.check(self.user, codes[1].replace("-", " ")))
        self.assertFalse(second_factor.check(self.user, ""))

    def test_database_does_not_hold_the_secret_or_codes(self):
        salt, codes = self.enable()
        row = str(SecondFactor.objects.filter(user=self.user).values().get())
        self.assertNotIn(second_factor.as_text(salt), row)
        self.assertNotIn(codes[0].replace("-", ""), row)
        with self.settings(SECRET_KEY="another-key"):
            other = second_factor.as_text(salt)
        self.assertNotEqual(second_factor.as_text(salt), other)

    def test_codes_cannot_be_guessed(self):
        salt, _codes = self.enable()
        self.log_in()
        for _ in range(10):
            self.client.post(reverse("users:code"), {"code": "abc"})
        self.client.post(reverse("users:code"), {"code": self.code(salt)})
        self.assertFalse(self.is_inside())

    def test_waiting_ends(self):
        salt, _codes = self.enable()
        self.log_in()
        self.user.set_password("changed-pass-9")  # владелец успел сменить пароль
        self.user.save()
        self.assertRedirects(self.client.post(reverse("users:code"), {"code": self.code(salt)}), reverse("users:login"))
        self.log_in(password="changed-pass-9")
        with mock.patch("users.views.time.time", return_value=time.time() + 301):
            self.assertRedirects(self.client.get(reverse("users:code")), reverse("users:login"))

    def test_turning_on_and_off(self):
        other = Client()
        self.log_in(other)
        self.log_in()
        url = reverse("users:second_factor")
        page = self.client.get(url)
        self.assertContains(page, "<svg")
        salt = self.client.session["new_factor"]
        self.assertContains(page, second_factor.as_text(salt))
        self.client.post(url, {"code": self.code(salt), "password": "wrong"})
        self.client.post(url, {"code": "123", "password": PASSWORD})
        self.assertFalse(SecondFactor.objects.exists())
        page = self.client.post(url, {"code": self.code(salt), "password": PASSWORD})
        self.assertEqual(len(re.findall(r"<code>\w{5}-\w{5}</code>", page.content.decode())), 8)
        self.assertTrue(self.is_inside())
        self.assertEqual(other.get(reverse("users:security")).status_code, 302)  # старые входы закрыты
        self.client.post(reverse("users:second_factor_off"), {"password": "wrong"})
        self.assertTrue(SecondFactor.objects.exists())
        self.client.post(reverse("users:second_factor_off"), {"password": PASSWORD})
        self.assertFalse(SecondFactor.objects.exists())
        self.assertEqual(len(mail.outbox), 2)

    def test_turned_on_from_two_devices_at_once(self):
        _salt, codes = self.enable()
        self.assertIsNone(self.enable()[1])
        self.assertEqual(second_factor.check(self.user, codes[0]), "backup")  # первые коды остались рабочими

    def test_letter_only_about_a_real_backup_code(self):
        salt, codes = self.enable()
        code = self.code(salt)
        self.log_in()
        self.client.post(reverse("users:code"), {"code": f"{code[:2]} {code[2:4]} {code[4:]}"})
        self.assertTrue(self.is_inside())
        self.assertEqual(len(mail.outbox), 0)
        other = Client()
        self.log_in(other)
        other.post(reverse("users:code"), {"code": codes[0]})
        self.assertEqual(len(mail.outbox), 1)

    def test_reset_closes_the_lost_phone(self):
        salt, _codes = self.enable()
        self.log_in()
        self.client.post(reverse("users:code"), {"code": self.code(salt)})
        self.assertTrue(self.client.session["second_factor"])
        call_command("reset_second_factor", "guest", stdout=mock.Mock())
        self.assertEqual(self.client.get(reverse("users:security")).status_code, 302)

    def test_lost_phone(self):
        self.enable()
        call_command("reset_second_factor", "guest", stdout=mock.Mock())
        self.log_in()
        self.assertTrue(self.is_inside())
        with self.assertRaises(CommandError):
            call_command("reset_second_factor", "guest")


@override_settings(ADMIN_SECOND_FACTOR=True)
class AdminTests(AccountCase):
    def setUp(self):
        super().setUp()
        User.objects.filter(pk=self.user.pk).update(is_staff=True, is_superuser=True)
        self.user.refresh_from_db()

    def test_password_is_not_enough(self):
        url = "/admin/users/user/"
        self.assertRedirects(self.client.get(url), f"/admin/login/?next={url}", fetch_redirect_response=False)
        login = self.client.get(f"/admin/login/?next={url}").url
        self.assertEqual(login, f"{reverse('users:login')}?next={url}")
        self.log_in()
        self.assertTrue(self.is_inside())
        self.assertEqual(self.client.get(url).status_code, 302)
        setup = self.client.get(url, follow=True)
        self.assertEqual(setup.request["PATH_INFO"], reverse("users:second_factor"))
        page = self.client.post(setup.request["PATH_INFO"], {
            "code": self.code(self.client.session["new_factor"]), "password": PASSWORD, "next": url,
        })
        self.assertContains(page, f'href="{url}"')
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_session_without_code_is_asked_for_it(self):
        salt, _codes = self.enable()
        self.client.force_login(self.user)
        page = self.client.get("/admin/", follow=True)
        self.assertEqual(page.request["PATH_INFO"], reverse("users:second_factor"))
        self.assertNotContains(page, "<code")
        self.client.post(page.request["PATH_INFO"], {"code": self.code(salt), "next": "/admin/"})
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_only_superuser_resets_codes(self):
        self.enable()
        staff = User.objects.create_user("staff", password=PASSWORD, is_staff=True)
        staff.user_permissions.set(Permission.objects.filter(content_type__app_label="users"))
        url = f"/admin/users/secondfactor/{SecondFactor.objects.get().pk}/delete/"
        for user, status in [(staff, 403), (self.user, 200)]:
            self.client.force_login(user)
            session = self.client.session
            session["second_factor"] = True
            session.save()
            self.assertEqual(self.client.get(url).status_code, status)

    def test_stranger_does_not_loop(self):
        User.objects.filter(pk=self.user.pk).update(is_staff=False, is_superuser=False)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/admin/", follow=True).request["PATH_INFO"], reverse("users:login"))
        self.assertEqual(self.client.get("/admin/login/?next=https://evil.example/").url, f"{reverse('users:login')}?next=/admin/")


class SessionTests(AccountCase):
    def test_logout_everywhere_else(self):
        other = Client()
        self.log_in(other)
        self.log_in()
        self.assertEqual(self.client.get(reverse("users:logout_others")).status_code, 405)
        self.client.post(reverse("users:logout_others"))
        self.assertEqual(self.client.get(reverse("users:security")).status_code, 200)
        self.assertEqual(other.get(reverse("users:security")).status_code, 302)
        self.log_in(other)
        self.assertEqual(other.get(reverse("users:security")).status_code, 200)

    def test_new_password(self):
        other = Client()
        self.log_in(other)
        self.log_in()
        new = {"new_password1": "brand-new-pass-9", "new_password2": "brand-new-pass-9"}
        self.client.post(reverse("users:password"), {"old_password": "wrong", **new})
        self.assertTrue(User.objects.get(pk=self.user.pk).check_password(PASSWORD))
        self.assertRedirects(self.client.post(reverse("users:password"), {"old_password": PASSWORD, **new}), reverse("users:security"))
        self.assertEqual(other.get(reverse("users:security")).status_code, 302)
        self.assertEqual(mail.outbox[0].to, ["guest@example.com"])

    def test_old_address_learns_about_the_new_one(self):
        self.log_in()
        self.client.post(reverse("users:email"), {"email": "thief@example.com", "password": PASSWORD})
        self.assertEqual(mail.outbox[0].to, ["guest@example.com"])

    def test_own_password_cannot_be_guessed_from_an_open_session(self):
        self.log_in()
        for _ in range(10):
            self.client.post(reverse("users:delete"), {"password": "wrong"})
        self.client.post(reverse("users:delete"), {"password": PASSWORD})
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())


class LimitTests(AccountCase):
    def test_one_password_on_many_names(self):
        for number in range(60):
            self.log_in(username=f"name-{number}", password="qwerty")
        self.log_in()
        self.assertFalse(self.is_inside())
        self.client.post(reverse("users:login"), {"username": "guest", "password": PASSWORD}, REMOTE_ADDR="10.0.0.9")
        self.assertTrue(self.is_inside())

    def test_accounts_from_one_address(self):
        def join(number, address="10.1.1.1"):
            return Client().post(reverse("users:signup"), {
                "username": f"new-{number}", "password1": "long-pass-42", "password2": "long-pass-42", "purpose": "tourist",
            }, REMOTE_ADDR=address).status_code
        self.assertEqual({join(number) for number in range(20)}, {302})
        self.assertEqual(join(20), 429)
        self.assertEqual(join(21, "10.1.1.2"), 302)
