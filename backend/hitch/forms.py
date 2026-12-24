import re

from django import forms
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _

from chat.service import check_public_text
from kuhiston.contacts import clean_contact
from places.models import City, Place

from .models import MAX_AHEAD_DAYS, MAX_PEOPLE, Driver, HitchPost


def stops(language, *, only_start=False):
    """{ключ: город или место}. У границы высаживать и ждать нельзя; на Памире ждут только в городе."""
    cities = City.objects.filter(country__is_active=True).select_related("country")
    places = Place.objects.published().filter(near_border=False).order_by(f"name_{language}", "name_ru")
    if only_start:
        places = places.filter(region__needs_permit=False)
    return {f"c{city.pk}": city for city in cities} | {f"p{place.pk}": place for place in places}


def choices(found, language, empty):
    groups = [(_("Города"), City), (_("Места"), Place)]
    return [("", empty)] + [
        (title, [(key, stop.get_name(language)) for key, stop in found.items() if isinstance(stop, model)]) for title, model in groups
    ]


class StopField(forms.ChoiceField):
    """Город или место из каталога."""

    def fill(self, found, language, empty=_("Выберите")):
        self.found = found
        self.choices = choices(found, language, empty)

    def clean(self, value):
        value = super().clean(value)
        return self.found[value] if value else None


class DirectionForm(forms.Form):
    """Фильтр «откуда — куда»."""

    start = StopField(label=_("Откуда"), required=False)
    finish = StopField(label=_("Куда"), required=False)

    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        found = stops(language)
        for name in ("start", "finish"):
            self.fields[name].fill(found, language, self.fields[name].label)


class PostForm(forms.ModelForm):
    start = StopField(label=_("Откуда"))
    finish = StopField(label=_("Куда"))
    is_adult = forms.BooleanField(label=_("Мне есть 18 лет"))

    field_order = ["start", "finish", "part", "day", "people", "money", "note", "women_only", "is_adult"]

    class Meta:
        model = HitchPost
        fields = ["part", "day", "people", "money", "note", "women_only"]
        labels = {"part": _("Когда"), "day": _("День"), "money": _("Деньги"), "note": _("Пара слов"), "women_only": _("Только женщина за рулём")}
        help_texts = {
            "note": _("Багаж, языки, по пути ли остановки. Без телефонов и точного места: их отправите в разговоре."),
            "part": _("«Прямо сейчас» исчезнет через два часа."),
            "women_only": _("Просьбу увидят только женщины-водители, которых проверил модератор. Ответа, возможно, придётся ждать дольше."),
        }
        widgets = {
            "part": forms.RadioSelect, "money": forms.RadioSelect,
            "day": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "people": forms.NumberInput(attrs={"min": 1, "max": MAX_PEOPLE}),
        }

    def __init__(self, *args, language, kind, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["start"].fill(stops(language, only_start=True), language)
        self.fields["finish"].fill(stops(language), language)
        self.fields["part"].choices = HitchPost.Part.choices
        self.fields["money"].choices = HitchPost.Money.choices
        self.fields["day"].initial = timezone.localdate()
        self.fields["day"].required = False  # для «прямо сейчас» день не нужен
        self.fields["people"].initial = 1
        self.fields["people"].label = _("Сколько вас") if kind == HitchPost.Kind.NEED else _("Сколько мест свободно")
        self.instance.kind = kind
        if kind == HitchPost.Kind.OFFER:
            del self.fields["women_only"]

    def clean_note(self):
        return check_public_text(self.cleaned_data["note"])

    def clean(self):
        cleaned = super().clean()
        today = timezone.localdate()
        if cleaned.get("part") == HitchPost.Part.NOW:
            cleaned["day"] = today
        day = cleaned.get("day")
        if "day" not in self.errors and (not day or not 0 <= (day - today).days <= MAX_AHEAD_DAYS):
            self.add_error("day", _("Выберите день в ближайшие две недели."))
        start, finish = cleaned.get("start"), cleaned.get("finish")
        if start and start == finish:
            self.add_error("finish", _("Выберите другое место."))
        for name, stop in (("start", start), ("finish", finish)):
            setattr(self.instance, f"{name}_city", stop if isinstance(stop, City) else None)
            setattr(self.instance, f"{name}_place", stop if isinstance(stop, Place) else None)
        if not self.errors:
            self.instance.day, self.instance.part = day, cleaned["part"]
            if self.instance.count_expiry() <= timezone.now():
                self.add_error("part", _("Это время уже прошло."))
        return cleaned


class DriverForm(forms.ModelForm):
    class Meta:
        model = Driver
        fields = ["car", "plate", "phone", "is_woman"]
        labels = {
            "car": _("Машина и цвет"), "plate": _("Номер машины"), "phone": _("Ваш телефон"), "is_woman": _("За рулём женщина"),
        }
        help_texts = {
            "car": _("Например: Opel Astra, серая."),
            "plate": _("Пассажир увидит номер, только когда вы оба согласитесь на поездку."),
            "phone": _("Увидит только модератор. После звонка у вас появится отметка «Проверен»."),
        }

    @cached_property
    def is_other_car(self):
        """Проверяли прежнюю машину и прежний телефон."""
        return bool({"car", "plate", "phone", "is_woman"} & set(self.changed_data))

    def clean_plate(self):
        plate = re.sub(r"[\s-]", "", self.cleaned_data["plate"]).upper()
        if not re.fullmatch(r"\w{5,12}", plate) or not re.search(r"\d", plate):
            raise forms.ValidationError(_("Проверьте номер машины."))
        return plate

    def clean_phone(self):
        phone = clean_contact(self.cleaned_data["phone"])
        if not re.fullmatch(r"\+?[\d\s().-]+", phone):
            raise forms.ValidationError(_("Нужен номер телефона."))
        return phone

    def clean_car(self):
        return check_public_text(self.cleaned_data["car"])

    def save(self, commit=True):
        if self.is_other_car:
            self.instance.is_checked = False
        return super().save(commit)
