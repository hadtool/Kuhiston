from django.core.management.base import BaseCommand, CommandError

from users import second_factor
from users.models import User


class Command(BaseCommand):
    help = "Выключает вход с кодом у человека, который потерял телефон и запасные коды."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, username, **options):
        if not second_factor.disable(User.objects.filter(username=username)):
            raise CommandError("У этого человека вход с кодом не включён.")
        self.stdout.write("Готово: теперь хватит пароля. Попросите сразу включить код заново.")
