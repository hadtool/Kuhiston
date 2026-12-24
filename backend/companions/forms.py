from datetime import timedelta

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.contacts import clean_contact
from places.models import City

from .models import CompanionPost

MAX_AHEAD = timedelta(days=365)


class CityField(forms.ModelChoiceField):
    language = "ru"

    def label_from_instance(self, city):
        return city.get_name(self.language)


class CompanionPostForm(forms.ModelForm):
    start_city = CityField(label=_("Откуда стартуем"), queryset=City.objects.none(), empty_label=None)
    is_adult = forms.BooleanField(label=_("Мне есть 18 лет"))

    class Meta:
        model = CompanionPost
        fields = ["start_city", "start_date", "days", "seats", "note", "contact"]
        labels = {
            "start_date": _("Дата старта"), "days": _("Сколько дней"), "seats": _("Сколько человек ищете"),
            "note": _("О поездке"), "contact": _("Телефон, email или Telegram"),
        }
        help_texts = {
            "note": _("Куда едете, на какой машине, как делите расходы, на каких языках говорите."),
            "contact": _("Увидят только те, кто вошёл в аккаунт. Чужой контакт не указывайте."),
        }
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "note": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["start_city"].queryset = City.objects.filter(country__is_active=True)
        self.fields["start_city"].language = language

    def clean_start_date(self):
        date = self.cleaned_data["start_date"]
        today = timezone.localdate()
        if date < today:
            raise forms.ValidationError(_("Эта дата уже прошла."))
        if date > today + MAX_AHEAD:
            raise forms.ValidationError(_("Выберите дату в ближайший год."))
        return date

    def clean_contact(self):
        return clean_contact(self.cleaned_data["contact"])
