from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.crypto import salted_hmac
from django.utils.translation import get_language
from django.utils.translation import gettext as _


class User(AbstractUser):
    """Пользователь с ролью в системе.

    Роли — по PROJECT.md раздел 3. Гость (незарегистрированный турист) моделью
    не описывается. Админ/основатель дополнительно использует is_superuser.
    """

    class Role(models.TextChoices):
        TOURIST = "tourist", "турист"
        VOLUNTEER = "volunteer", "волонтёр"
        PLACE_OWNER = "place_owner", "владелец места"
        ADMIN = "admin", "администратор"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.TOURIST,
        verbose_name="роль",
        help_text="Работает только «администратор». Остальное решают две галочки ниже.",
    )
    # Права совмещаются: один человек и путешествует, и добавляет места, и держит гостевой дом.
    volunteer = models.BooleanField(default=False, verbose_name="добавляет места")
    business = models.BooleanField(default=False, verbose_name="размещает объявления и туры")
    language = models.CharField(
        max_length=5, choices=settings.LANGUAGES, default=settings.LANGUAGE_CODE, verbose_name="язык писем",
    )
    # Растёт, когда человек нажал «Выйти на всех устройствах».
    session_epoch = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        verbose_name = "пользователь"
        verbose_name_plural = "пользователи"

    def _get_session_auth_hash(self, secret=None):
        """Django сверяет эту строку в каждом запросе: сменилась — сессия закрыта."""
        value = super()._get_session_auth_hash(secret)
        if not self.session_epoch:
            return value  # у остальных вход не сбросится
        return salted_hmac("users.session_epoch", f"{value}:{self.session_epoch}", secret=secret, algorithm="sha256").hexdigest()

    @property
    def public_name(self):
        """Имя для чужих глаз: в логин часто вписывают свою почту или телефон."""
        name = self.get_username()
        if "@" in name or sum(char.isdigit() for char in name) >= 7:
            return _("Путешественник")
        return name

    def remember_language(self):
        """Письма приходят на том языке, на котором человек пользуется сайтом."""
        language = get_language()
        if language in dict(settings.LANGUAGES) and language != self.language:
            self.language = language
            self.save(update_fields=["language"])

    def allow(self, right):
        """Открывает кабинет «volunteer» или «business». Публикует всё равно модератор."""
        if not getattr(self, right):
            setattr(self, right, True)
            self.save(update_fields=[right])

    def is_volunteer(self):
        return self.volunteer

    def is_place_owner(self):
        return self.business

    def is_admin(self):
        return self.role == self.Role.ADMIN or self.is_superuser


class SecondFactor(models.Model):
    """Второй шаг входа. Как из salt получается секрет — см. second_factor.py."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="second_factor", verbose_name="человек")
    salt = models.CharField(max_length=64, editable=False)
    last_step = models.BigIntegerField(default=0, editable=False)
    backup_codes = models.JSONField(default=list, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="включён")

    class Meta:
        verbose_name = "второй шаг входа"
        verbose_name_plural = "второй шаг входа"

    def __str__(self):
        return self.user.get_username()
