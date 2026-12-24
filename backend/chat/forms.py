from django import forms
from django.utils.translation import gettext_lazy as _

from kuhiston.geo import parse_pair

from .service import check_public_text

MAX_UPLOAD = 12 * 1024 * 1024
MAX_PIXELS = 60_000_000  # больше телефоны не снимают, а распаковка такого файла займёт всю память сервера


class FirstMessageForm(forms.Form):
    text = forms.CharField(
        label=_("Ваш вопрос"), max_length=500, widget=forms.Textarea(attrs={"rows": 4}),
        help_text=_("Без ссылок и телефонов. Следующее сообщение можно отправить после ответа."),
    )

    def clean_text(self):
        return check_public_text(self.cleaned_data["text"])


class MessageForm(forms.Form):
    text = forms.CharField(max_length=1000, required=False)
    photo = forms.ImageField(required=False)
    point = forms.CharField(required=False)
    nonce = forms.CharField(max_length=40, required=False)

    def clean_photo(self):
        photo = self.cleaned_data["photo"]
        if photo:
            width, height = photo.image.size
            if photo.size > MAX_UPLOAD or width * height > MAX_PIXELS:
                raise forms.ValidationError(_("Фото слишком большое. Уменьшите его и попробуйте снова."))
        return photo

    def clean_point(self):
        value = self.cleaned_data["point"]
        if not value:
            return None
        try:
            return parse_pair(value)
        except ValueError:
            raise forms.ValidationError(_("Не удалось прочитать координаты.")) from None

    def clean(self):
        cleaned = super().clean()
        if not self.errors and not (cleaned.get("text") or cleaned.get("photo") or cleaned.get("point")):
            raise forms.ValidationError(_("Напишите сообщение или добавьте фото."))
        return cleaned


class ComplaintForm(forms.Form):
    reason = forms.CharField(
        label=_("Что случилось"), max_length=500, required=False, widget=forms.Textarea(attrs={"rows": 3}),
    )
