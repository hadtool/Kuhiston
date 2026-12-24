"""Выдуманные хозяева, чтобы посмотреть раздел «В гости бесплатно». Только при DEBUG.

Убрать: manage.py seed_demo_hosts --clear
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from hosting.models import Host
from places.models import City

HOSTS = [
    ("Семья Назаровых", "khorog", "family", ["bed", "meal", "talk"], 3, "Русский, English, шуғнонӣ",
     "Выдуманный пример. Живём в доме с садом, трое детей учат английский. Гостю дадим отдельную комнату и ужин."),
    ("Мавзуна", "panjakent", "woman", ["meal", "walk"], 2, "Тоҷикӣ, Русский",
     "Выдуманный пример. Учу в школе истории, покажу древний город и угощу пловом. Ночлег не предлагаю."),
    ("Фаррух", "dushanbe", "man", ["bed", "talk"], 1, "Тоҷикӣ, English",
     "Выдуманный пример. Студент, есть диван в гостиной. Рад поговорить по-английски и показать вечерний город."),
]


class Command(BaseCommand):
    help = "Добавляет или убирает выдуманных хозяев. Только для разработки."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="убрать все примеры")

    @transaction.atomic
    def handle(self, *args, clear=False, **options):
        if not clear and not settings.DEBUG:
            raise CommandError("Примеры нельзя добавлять на настоящий сайт.")
        Host.objects.filter(is_demo=True).delete()
        if clear:
            self.stdout.write("Примеры убраны.")
            return
        for name, city, household, offers, guests, languages, about in HOSTS:
            Host.objects.create(
                name=name, city=City.objects.get(code=city), household=household, offers=offers, guests_max=guests,
                languages=languages, about=about, address="—", contact="—", is_demo=True,
                moderation_status=Host.ModerationStatus.PUBLISHED,
            )
        self.stdout.write(f"Добавлено примеров: {len(HOSTS)}.")
