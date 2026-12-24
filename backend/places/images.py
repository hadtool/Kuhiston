"""Подготовка фотографий к вебу: размер, ориентация, без метаданных."""

from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from PIL import Image, ImageOps

MAX_SIDE = 1600
JPEG_QUALITY = 82
THUMB_SIDE = 640  # карточка в каталоге; в горах каждый лишний килобайт — секунды ожидания
THUMB_QUALITY = 68


def shrink_image(field_file, side=MAX_SIDE, quality=JPEG_QUALITY):
    """Возвращает JPEG не больше side по длинной стороне, без EXIF."""
    field_file.seek(0)
    with Image.open(field_file) as source:
        source.draft("RGB", (side * 2, side * 2))  # JPEG сразу читаем уменьшенным: полный снимок занял бы сотни мегабайт
        image = ImageOps.exif_transpose(source)
        image.thumbnail((side, side))
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            background = Image.new("RGB", image.size, "white")
            background.paste(image, mask=image.getchannel("A"))
            image = background
        else:
            image = image.convert("RGB")
        buffer = BytesIO()
        image.save(buffer, "JPEG", quality=quality, optimize=True, progressive=True)
    return ContentFile(buffer.getvalue(), name=f"{Path(field_file.name).stem}.jpg")


def make_thumb(field_file):
    return shrink_image(field_file, THUMB_SIDE, THUMB_QUALITY)


class ThumbnailMixin:
    """Для моделей с полями image и thumb: сжимает новый снимок и делает к нему миниатюру."""

    def prepare_image(self):
        if not self.image:
            self.thumb = ""
        elif not self.image._committed:
            # Только что загруженный файл: уменьшаем и убираем EXIF (там бывает GPS автора).
            self.image = shrink_image(self.image)
            self.thumb = make_thumb(self.image)

    @property
    def small_url(self):
        return self.thumb.url if self.thumb else self.image.url
