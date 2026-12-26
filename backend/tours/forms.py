from datetime import timedelta

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.contacts import clean_contact
from kuhiston.moderation import FORBIDDEN_WORDS, find_forbidden_words
from kuhiston.translated import set_translated
from places.images import check_upload
from places.models import City, Place

from .models import Agency, ModerationStatus, Tour, TourDeparture, TourRequest

MAX_AHEAD = timedelta(days=730)


def _status_for(text):
    rude = any(find_forbidden_words(text, code) for code in FORBIDDEN_WORDS)
    return ModerationStatus.REJECTED if rude else ModerationStatus.PENDING


def _future_date(date):
    today = timezone.localdate()
    if date and date < today:
        raise forms.ValidationError(_("Эта дата уже прошла."))
    if date and date > today + MAX_AHEAD:
        raise forms.ValidationError(_("Выберите дату в ближайшие два года."))
    return date


class AgencyForm(forms.ModelForm):
    description = forms.CharField(
        label=_("О вас"), max_length=3000, widget=forms.Textarea(attrs={"rows": 5}),
        help_text=_("Сколько лет работаете, куда возите, на каких языках говорите."),
    )
    field_order = ["name", "description", "city"]

    class Meta:
        model = Agency
        fields = ["name", "city", "phone", "has_whatsapp", "email", "website", "license_number"]
        labels = {
            "name": _("Название агентства"), "city": _("Город"), "phone": _("Телефон"),
            "has_whatsapp": _("На этом номере есть WhatsApp"), "email": _("Email для уведомлений о заявках"),
            "website": _("Сайт или страница в соцсети"), "license_number": _("Номер лицензии, если есть"),
        }
        widgets = {
            "phone": forms.TextInput(attrs={"type": "tel", "placeholder": "+992 …"}),
            "website": forms.URLInput(attrs={"placeholder": "https://"}),
        }

    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.language = language
        self.fields["city"].queryset = City.objects.filter(country__is_active=True)
        self.fields["city"].label_from_instance = lambda city: city.get_name(language)
        self.fields["phone"].required = True
        if self.instance.pk:
            self.fields["description"].initial = self.instance.get_description(language)

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if sum(char.isdigit() for char in phone) < 7:
            raise forms.ValidationError(_("Проверьте номер телефона."))
        return phone

    def save(self, owner):
        agency = self.instance
        agency.owner = owner
        set_translated(agency, "description", self.cleaned_data["description"], self.language)
        # Отметку «проверено» ставили другой фирме: сменились название или лицензия — проверяем заново.
        if not agency.pk or {"name", "license_number", "description", "website"} & set(self.changed_data):
            agency.moderation_status = _status_for(f"{agency.name} {self.cleaned_data['description']}")
        if {"name", "license_number", "phone", "email", "website"} & set(self.changed_data):
            agency.is_verified = False
        agency.save()
        return agency


class TourForm(forms.ModelForm):
    name = forms.CharField(label=_("Название тура"), max_length=200)
    description = forms.CharField(
        label=_("Программа по дням"), max_length=8000, widget=forms.Textarea(attrs={"rows": 8}),
        help_text=_("Например: «День 1. Душанбе — Искандеркуль, ночь в гостевом доме»."),
    )
    included = forms.CharField(
        label=_("Что входит в цену, а что нет"), max_length=2000, widget=forms.Textarea(attrs={"rows": 4}),
    )
    field_order = ["name", "description", "included", "days", "price", "currency", "group_max", "languages", "image", "places"]

    class Meta:
        model = Tour
        fields = ["days", "price", "currency", "group_max", "languages", "image", "places"]
        labels = {
            "days": _("Сколько дней"), "price": _("Цена с человека, от"), "currency": _("Валюта"),
            "group_max": _("Человек в группе, не больше"), "languages": _("Языки гида"), "image": _("Фото"),
            "places": _("Какие места увидят туристы"),
        }
        widgets = {
            "languages": forms.TextInput(attrs={"placeholder": "English, Русский"}),
            "image": forms.FileInput(attrs={"accept": "image/*"}), "places": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, agency, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.agency, self.language = agency, language
        self.fields["places"].queryset = Place.objects.published().filter(region__country=agency.city.country)
        self.fields["places"].label_from_instance = lambda place: place.get_name(language)
        if self.instance.pk:
            for field in ("name", "description", "included"):
                self.fields[field].initial = getattr(self.instance, f"get_{field}")(language)

    def clean_group_max(self):
        group = self.cleaned_data["group_max"]
        if self.instance.pk and self.instance.departures.filter(start_date__gte=timezone.localdate(), seats__gt=group).exists():
            raise forms.ValidationError(_("Есть выезды, где мест больше. Сначала удалите эти даты."))
        return group

    def clean_image(self):
        image = self.cleaned_data["image"]
        if "image" in self.changed_data:
            check_upload(image)
        return image

    def save(self):
        tour = self.instance
        tour.agency = self.agency
        for field in ("name", "description", "included"):
            set_translated(tour, field, self.cleaned_data[field], self.language)
        if not tour.pk or {"name", "description", "included", "image", "languages"} & set(self.changed_data):
            tour.moderation_status = _status_for(" ".join(self.cleaned_data[f] for f in ("name", "description", "included", "languages")))
        return super().save()


class DepartureForm(forms.ModelForm):
    class Meta:
        model = TourDeparture
        fields = ["start_date", "seats"]
        labels = {"start_date": _("Дата выезда"), "seats": _("Мест всего")}
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, tour, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.tour = tour
        self.fields["seats"].initial = tour.group_max

    def clean_start_date(self):
        date = _future_date(self.cleaned_data["start_date"])
        if self.instance.tour.departures.filter(start_date=date).exists():
            raise forms.ValidationError(_("Такая дата уже есть."))
        return date


class TourRequestForm(forms.ModelForm):
    class Meta:
        model = TourRequest
        fields = ["departure", "start_date", "people", "tourist_name", "tourist_contact", "notes"]
        labels = {
            "departure": _("Дата выезда"), "start_date": _("Или своя дата"), "people": _("Сколько человек"),
            "tourist_name": _("Имя"), "tourist_contact": _("Телефон, email или Telegram"), "notes": _("Комментарий"),
        }
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "tourist_contact": forms.TextInput(attrs={"placeholder": "+992 …"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, tour, **kwargs):
        super().__init__(*args, **kwargs)
        self.tour = tour
        ahead = tour.departures.filter(start_date__gte=timezone.localdate()).with_free_seats().filter(free__gt=0)
        if ahead or self.data.get("departure"):  # последние места могли занять, пока форма была открыта
            self.fields["departure"].queryset = ahead
            self.fields["departure"].empty_label = _("Договоримся о дате")
            self.fields["departure"].error_messages["invalid_choice"] = _("На этот выезд мест уже нет. Выберите другую дату.")
            self.fields["departure"].label_from_instance = lambda d: _("%(date)s, свободно мест: %(free)s") % {
                "date": f"{d.start_date:%d.%m.%Y}", "free": d.free,
            }
        else:
            del self.fields["departure"]
            self.fields["start_date"].label = _("Когда хотите поехать")

    def clean_start_date(self):
        return _future_date(self.cleaned_data["start_date"])

    def clean_tourist_contact(self):
        return clean_contact(self.cleaned_data["tourist_contact"])

    def clean(self):
        cleaned = super().clean()
        departure, people = cleaned.get("departure"), cleaned.get("people")
        if not departure and cleaned.get("start_date"):
            # Своя дата совпала с выездом: места считаем там же, иначе продали бы лишние.
            departure = self.tour.departures.filter(start_date=cleaned["start_date"]).with_free_seats().first()
        if departure:
            cleaned["departure"], cleaned["start_date"] = departure, departure.start_date
            if people and people > departure.free:
                self.add_error("people", _("На эту дату столько мест нет. Свободно: %s.") % departure.free)
        elif people and people > self.tour.group_max:
            self.add_error("people", _("В группу берут не больше %s человек.") % self.tour.group_max)
        return cleaned
