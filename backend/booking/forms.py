import re

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.geo import haversine_km
from kuhiston.moderation import FORBIDDEN_WORDS, find_forbidden_words
from places.models import Place

from .models import BookingObject, BookingRequest

# Дальше этого расстояния от любого известного места координаты почти наверняка ошибочны.
MAX_DISTANCE_KM = 250


class BookingObjectForm(forms.ModelForm):
    """Объявление владельца. Пишет на одном языке, модератор может добавить остальные."""

    name = forms.CharField(label=_("Название"), max_length=200)
    description = forms.CharField(
        label=_("Описание"), max_length=3000, widget=forms.Textarea(attrs={"rows": 5}),
        help_text=_("Что входит в цену, на каких языках говорите, как вас найти."),
    )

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
            nearest = min(
                Place.objects.published().select_related("region__country"),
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


class BookingRequestForm(forms.ModelForm):
    """Форма заявки на бронирование (без онлайн-оплаты, PROJECT.md раздел 7)."""

    class Meta:
        model = BookingRequest
        fields = ["tourist_name", "tourist_contact", "check_in", "check_out", "notes", "pay_on_site"]
        labels = {
            "tourist_name": _("Имя"),
            "tourist_contact": _("Телефон или email"),
            "check_in": _("Дата заезда"),
            "check_out": _("Дата выезда"),
            "notes": _("Комментарий"),
            "pay_on_site": _("Оплата на месте"),
        }
        widgets = {
            "tourist_name": forms.TextInput(attrs={"placeholder": _("Иван Иванов")}),
            "tourist_contact": forms.TextInput(attrs={"placeholder": _("Телефон или email")}),
            "check_in": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "check_out": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def clean(self):
        cleaned = super().clean()
        check_in = cleaned.get("check_in")
        check_out = cleaned.get("check_out")
        if check_in and check_in < timezone.localdate():
            self.add_error("check_in", _("Дата заезда уже прошла."))
        if check_in and check_out and check_out < check_in:
            raise forms.ValidationError(_("Дата выезда не может быть раньше даты заезда."))
        return cleaned
