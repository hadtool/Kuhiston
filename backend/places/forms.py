from django import forms
from django.utils.translation import gettext_lazy as _

from kuhiston.seasons import SEASONS

from .models import Place


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    """Проверяет каждое из нескольких загруженных изображений."""

    def clean(self, data, initial=None):
        single_clean = super().clean
        if not data:
            return []
        if not isinstance(data, (list, tuple)):
            data = [data]
        return [single_clean(item, initial) for item in data]


class VolunteerPlaceForm(forms.ModelForm):
    """Форма, через которую волонтёр отправляет место на модерацию."""

    recommended_seasons = forms.MultipleChoiceField(
        label=_("Лучшее время года"),
        choices=SEASONS,
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    photos = MultipleImageField(
        label=_("Фотографии"),
        required=False,
        widget=MultipleFileInput(attrs={"accept": "image/*"}),
        help_text=_("Можно выбрать несколько фотографий."),
    )

    class Meta:
        model = Place
        fields = [
            "name_ru", "name_en", "name_tg",
            "description_ru", "description_en", "description_tg",
            "category", "region", "latitude", "longitude", "elevation_m", "visit_minutes",
            "opening_hours", "entrance_fee", "access_difficulty", "recommended_seasons",
        ]
        labels = {
            "name_ru": _("Название (русский)"),
            "name_en": _("Название (английский)"),
            "name_tg": _("Название (таджикский)"),
            "description_ru": _("Описание (русский)"),
            "description_en": _("Описание (английский)"),
            "description_tg": _("Описание (таджикский)"),
            "category": _("Категория"),
            "region": _("Регион"),
            "latitude": _("Широта"),
            "longitude": _("Долгота"),
            "elevation_m": _("Высота, м"),
            "visit_minutes": _("Время на посещение, мин"),
            "opening_hours": _("Часы работы"),
            "entrance_fee": _("Входная цена, в валюте страны"),
            "access_difficulty": _("Сложность доступа"),
        }
        widgets = {
            "description_ru": forms.Textarea(attrs={"rows": 4}),
            "description_en": forms.Textarea(attrs={"rows": 4}),
            "description_tg": forms.Textarea(attrs={"rows": 4}),
            "opening_hours": forms.Textarea(attrs={"rows": 2}),
            "latitude": forms.NumberInput(attrs={"step": "0.000001"}),
            "longitude": forms.NumberInput(attrs={"step": "0.000001"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Для корректной карточки места все три версии текста обязательны.
        for field_name in (
            "name_ru", "name_en", "name_tg",
            "description_ru", "description_en", "description_tg",
        ):
            self.fields[field_name].required = True
        self.fields["visit_minutes"].required = False

    def clean_visit_minutes(self):
        """Волонтёр может не знать, сколько длится визит, — берём обычное значение."""
        return self.cleaned_data["visit_minutes"] or Place._meta.get_field("visit_minutes").default

    def clean_latitude(self):
        value = self.cleaned_data["latitude"]
        if not -90 <= value <= 90:
            raise forms.ValidationError(_("Широта должна быть в диапазоне от −90 до 90."))
        return value

    def clean_longitude(self):
        value = self.cleaned_data["longitude"]
        if not -180 <= value <= 180:
            raise forms.ValidationError(_("Долгота должна быть в диапазоне от −180 до 180."))
        return value
