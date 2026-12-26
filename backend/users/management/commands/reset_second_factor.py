from django.core.management.base import BaseCommand, CommandError

from users.models import SecondFactor


class Command(BaseCommand):
    help = "Выключает вход с кодом у человека, который потерял телефон и запасные коды."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, username, **options):
        deleted, _details = SecondFactor.objects.filter(user__username=username).delete()
        if not deleted:
            raise CommandError("У этого человека вход с кодом не включён.")
        self.stdout.write("Готово: теперь хватит пароля. Попросите сразу включить код заново.")
