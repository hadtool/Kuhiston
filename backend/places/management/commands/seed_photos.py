"""Фотографии со свободными лицензиями для мест, у которых своих фото ещё нет.

Файлы лежат в репозитории (places/seed_photos), поэтому на Render они
восстанавливаются при каждой сборке. Повторный запуск безопасен.
"""

import json
from pathlib import Path

from django.core.files import File
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand

from places.images import make_thumb
from places.models import Place, PlacePhoto

SOURCE = Path(__file__).resolve().parents[2] / "seed_photos"
FOLDER = "places/free"


class Command(BaseCommand):
    help = "Добавляет местам фото с Wikimedia Commons с указанием авторов."

    def handle(self, *args, **options):
        added = restored = 0
        for photo in json.loads((SOURCE / "credits.json").read_text("utf-8")):
            name = f"{FOLDER}/{photo['file']}"
            if not default_storage.exists(name):
                default_storage.save(name, ContentFile((SOURCE / photo["file"]).read_bytes()))
                restored += 1
            thumb = f"{FOLDER}/thumbs/{photo['file']}"
            if not default_storage.exists(thumb):
                with (SOURCE / photo["file"]).open("rb") as source:
                    default_storage.save(thumb, make_thumb(File(source, name=photo["file"])))
            for place in Place.objects.filter(name_ru=photo["place"]):
                # Фото людей важнее: если у места есть хоть одно своё, ничего не добавляем.
                if place.photos.exclude(image__startswith=FOLDER).exists():
                    continue
                _, created = PlacePhoto.objects.get_or_create(place=place, image=name, defaults={
                    "author": photo["author"][:160], "license": photo["license"],
                    "license_url": photo["license_url"], "source_url": photo["source_url"],
                    "sort_order": photo["order"],
                })
                added += created
            PlacePhoto.objects.filter(image=name).exclude(thumb=thumb).update(thumb=thumb)
        self.stdout.write(self.style.SUCCESS(f"Новых фото: {added}, записано файлов: {restored}"))
