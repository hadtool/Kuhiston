import re
from datetime import timedelta

from django import forms
from django.core.validators import validate_email
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.geo import haversine_km
from kuhiston.moderation import FORBIDDEN_WORDS, find_forbidden_words
from places.models import Country, Place

from .models import BookingObject, BookingRequest, GuestReview

# Дальше этого расстояния от любого известного места координаты почти наверняка ошибочны.
MAX_DISTANCE_KM = 250

MAX_AHEAD = timedelta(days=730)


class BookingObjectForm(forms.ModelForm):
    """Объявление владельца. Пишет на одном языке, модератор может добавить остальные."""

    name = forms.CharField(label=_("Название"), max_length=200)
    # У границы ближайшее место бывает в соседней стране, а от страны зависят валюта и код телефона.
    country = forms.ModelChoiceField(label=_("Страна"), queryset=Country.objects.none(), empty_label=None)
    description = forms.CharField(
        label=_("Описание"), max_length=3000, widget=forms.Textarea(attrs={"rows": 5}),
        help_text=_("Что входит в цену, на каких языках говорите, как вас найти."),
    )

    field_order = [
        "category", "name", "description", "price_from", "price_unit", "phone", "has_whatsapp", "email", "website", "country",
    ]

    class Meta:
        model = BookingObject
        fields = [
            "category", "name", "description", "price_from", "price_unit", "phone", "has_whatsapp",
            "email", "website", "latitude", "longitude", "image",
        ]
        labels = {
            "category": _("Что вы предлагаете"),
            "price_from": _("Цена от, в валюте страны"),
            "price_unit": _("За что цена"),
            "phone": _("Телефон"),
            "has_whatsapp": _("На этом номере есть WhatsApp"),
            "email": _("Email для уведомлений о заявках"),
            "website": _("Сайт или страница в соцсети"),
            "latitude": _("Широта"),
            "longitude": _("Долгота"),
            "image": _("Фото"),
        }
        widgets = {
            "phone": forms.TextInput(attrs={"type": "tel", "placeholder": "+992 …"}),
            "website": forms.URLInput(attrs={"placeholder": "https://"}),
            "latitude": forms.NumberInput(attrs={"step": "0.000001"}),
            "longitude": forms.NumberInput(attrs={"step": "0.000001"}),
            "image": forms.FileInput(attrs={"accept": "image/*"}),
        }

    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.language = language
        self.fields["country"].queryset = Country.objects.active()
        self.fields["country"].label_from_instance = lambda country: country.get_name(language)
        if self.fields["country"].queryset.count() < 2:
            del self.fields["country"]  # выбирать не из чего
        elif self.instance.pk:
            self.fields["country"].initial = self.instance.region.country_id
        self.fields["category"].label_from_instance = lambda category: category.get_name(language)
        self.fields["phone"].required = True
        if self.instance.pk:
            self.fields["name"].initial = self.instance.get_name(language)
            self.fields["description"].initial = self.instance.get_description(language)

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if len(re.sub(r"\D", "", phone)) < 7:
            raise forms.ValidationError(_("Проверьте номер телефона."))
        return phone

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("price_from") and not cleaned.get("price_unit"):
            self.add_error("price_unit", _("Укажите, за что эта цена."))
        lat, lng = cleaned.get("latitude"), cleaned.get("longitude")
        if lat is not None and lng is not None:
            places = Place.objects.published().select_related("region__country")
            if cleaned.get("country"):
                places = places.filter(region__country=cleaned["country"])
            nearest = min(
                places,
                key=lambda place: haversine_km(float(lat), float(lng), *place.get_coordinates()), default=None,
            )
            if nearest is None or haversine_km(float(lat), float(lng), *nearest.get_coordinates()) > MAX_DISTANCE_KM:
                self.add_error("latitude", _("Точка далеко от всех известных мест. Проверьте координаты."))
            else:
                cleaned["region"] = nearest.region
                digits = re.sub(r"\D", "", cleaned.get("phone") or "")
                if len(digits) == 9:  # местный номер без кода страны
                    cleaned["phone"] = f"{nearest.region.country.phone_prefix} {digits}"
        return cleaned

    def save(self, owner):
        obj = self.instance
        obj.owner = owner
        obj.region = self.cleaned_data["region"]
        for field in ("name", "description"):
            value = self.cleaned_data[field]
            before, russian = getattr(obj, f"{field}_{self.language}"), getattr(obj, f"{field}_ru")
            setattr(obj, f"{field}_{self.language}", value)
            # Русский — запасной вариант для всех языков. Если там копия этого же текста, обновляем и её.
            if not russian or russian == before:
                setattr(obj, f"{field}_ru", value)
        # Сменил цену или телефон — остаётся на сайте. Сменил то, что видят люди, — снова на проверку.
        if not obj.pk or {"name", "description", "image", "website", "category"} & set(self.changed_data):
            obj.moderation_status = BookingObject.ModerationStatus.PENDING
        text = f"{self.cleaned_data['name']} {self.cleaned_data['description']}"
        if any(find_forbidden_words(text, code) for code in FORBIDDEN_WORDS):
            obj.moderation_status = BookingObject.ModerationStatus.REJECTED
        obj.save()
        obj.link_nearby_places()
        return obj


class GuestReviewForm(forms.ModelForm):
    class Meta:
        model = GuestReview
        fields = ["rating", "text"]
        labels = {"rating": _("Ваша оценка"), "text": _("Что стоит знать другим?")}
        widgets = {"text": forms.Textarea(attrs={"rows": 4, "maxlength": 2000})}


class BookingRequestForm(forms.ModelForm):
    """Форма заявки на бронирование (без онлайн-оплаты, PROJECT.md раздел 7)."""

    class Meta:
        model = BookingRequest
        fields = ["tourist_name", "tourist_contact", "check_in", "check_out", "notes", "pay_on_site"]
        labels = {
            "tourist_name": _("Имя"),
            "tourist_contact": _("Телефон, email или Telegram"),
            "check_in": _("Дата заезда"),
            "check_out": _("Дата выезда"),
            "notes": _("Комментарий"),
            "pay_on_site": _("Оплата на месте"),
        }
        widgets = {
            "tourist_name": forms.TextInput(attrs={"placeholder": _("Иван Иванов")}),
            "tourist_contact": forms.TextInput(attrs={"placeholder": "+992 …"}),
            "check_in": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "check_out": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_tourist_contact(self):
        """По контакту владелец ответит туристу, поэтому он должен быть настоящим."""
        contact = self.cleaned_data["tourist_contact"].strip()
        if re.fullmatch(r"@\w{4,32}", contact) or re.fullmatch(r"\+?[\d\s().-]+", contact) and len(re.sub(r"\D", "", contact)) >= 7:
            return contact
        try:
            validate_email(contact)
        except forms.ValidationError:
            raise forms.ValidationError(_("Укажите телефон, email или имя в Telegram, например @ivan.")) from None
        return contact

    def clean(self):
        cleaned = super().clean()
        check_in = cleaned.get("check_in")
        check_out = cleaned.get("check_out")
        if check_in and check_in < timezone.localdate():
            self.add_error("check_in", _("Дата заезда уже прошла."))
        latest = timezone.localdate() + MAX_AHEAD
        for name in ("check_in", "check_out"):
            if cleaned.get(name) and cleaned[name] > latest:
                self.add_error(name, _("Выберите дату в ближайшие два года."))
        if check_out and not check_in and "check_in" not in self.errors:
            self.add_error("check_in", _("Укажите дату заезда."))
        if check_in and check_out and check_out < check_in:
            raise forms.ValidationError(_("Дата выезда не может быть раньше даты заезда."))
        return cleaned
