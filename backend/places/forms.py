from django import forms
from django.utils.translation import gettext_lazy as _

from kuhiston.seasons import SEASONS
from kuhiston.translated import set_translated

from .images import check_upload
from .models import Place, Region


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


MAX_PHOTOS = 8


class MultipleImageField(forms.ImageField):
    """Проверяет каждое из нескольких загруженных изображений."""

    def clean(self, data, initial=None):
        single_clean = super().clean
        if not data:
            return []
        if not isinstance(data, (list, tuple)):
            data = [data]
        for item in data:
            check_upload(item)
        return [single_clean(item, initial) for item in data]


class VolunteerPlaceForm(forms.ModelForm):
    """Форма, через которую волонтёр отправляет место на модерацию.

    Пишет на одном языке: требование трёх сразу отсекало почти всех. Остальные добавит модератор.
    """

    name = forms.CharField(label=_("Название"), max_length=200)
    description = forms.CharField(
        label=_("Описание"), max_length=5000, widget=forms.Textarea(attrs={"rows": 5}),
        help_text=_("Чем интересно, как добраться, что знать заранее. Своими словами, без копирования чужих текстов."),
    )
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
        help_text=_("До 8 своих фотографий. Если на них есть люди, спросите их согласия."),
    )

    field_order = ["name", "description", "photos", "category", "region"]

    class Meta:
        model = Place
        fields = [
            "category", "region", "latitude", "longitude", "elevation_m", "visit_minutes",
            "opening_hours", "entrance_fee", "access_difficulty", "recommended_seasons",
        ]
        labels = {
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
            "opening_hours": forms.Textarea(attrs={"rows": 2}),
            "latitude": forms.NumberInput(attrs={"step": "0.000001"}),
            "longitude": forms.NumberInput(attrs={"step": "0.000001"}),
        }

    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.language = language
        self.fields["visit_minutes"].required = False
        if self.instance.pk:
            self.fields["name"].initial = self.instance.get_name(language)
            self.fields["description"].initial = self.instance.get_description(language)
        self.fields["region"].queryset = Region.objects.filter(country__is_active=True).exclude(code="")
        for field in ("category", "region"):
            self.fields[field].label_from_instance = lambda obj: obj.get_name(language)

    def clean_photos(self):
        photos = self.cleaned_data["photos"]
        if len(photos) > MAX_PHOTOS:
            raise forms.ValidationError(_("Можно приложить не больше 8 фотографий."))
        return photos

    def save(self, commit=True):
        for field in ("name", "description"):
            set_translated(self.instance, field, self.cleaned_data[field], self.language)
        return super().save(commit)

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
