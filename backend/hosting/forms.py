from datetime import timedelta

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from kuhiston.contacts import clean_contact
from kuhiston.moderation import FORBIDDEN_WORDS, find_forbidden_words
from places.models import City

from .models import Host, StayReport, StayRequest, StayReview

ADULT = _("Мне исполнилось 18 лет")
MIN_ABOUT = 40
# Поля, после правки которых анкету снова смотрит модератор.
CHECKED = {"name", "about", "address", "contact", "city", "household", "languages"}


def _clean_about(value):
    text = value.strip()
    if len(text) < MIN_ABOUT:
        raise forms.ValidationError(_("Расскажите чуть подробнее: незнакомому человеку важно понять, кто вы."))
    if any(find_forbidden_words(text, code) for code in FORBIDDEN_WORDS):
        raise forms.ValidationError(_("Уберите грубые слова."))
    return text


class HostForm(forms.ModelForm):
    offers = forms.MultipleChoiceField(label=_("Что предлагаете"), choices=Host.Offer.choices, widget=forms.CheckboxSelectMultiple)
    adult = forms.BooleanField(label=ADULT)
    free = forms.BooleanField(label=_("Я принимаю гостей бесплатно и не прошу денег, залога или покупок"))

    class Meta:
        model = Host
        fields = ["name", "city", "household", "offers", "guests_max", "languages", "about", "address", "contact"]
        labels = {
            "name": _("Как вас зовут"), "city": _("Город или ближайший к вам"), "household": _("Кто живёт дома"),
            "guests_max": _("Сколько гостей примете"), "languages": _("На каких языках говорите"),
            "about": _("О себе и доме"), "address": _("Адрес"), "contact": _("Телефон, email или Telegram"),
        }
        help_texts = {
            "about": _("Кто вы, где будет спать гость, какие в доме правила. Адрес и телефон здесь не пишите."),
            "address": _("Увидит только гость, которого вы приняли."),
            "contact": _("Увидит только гость, которого вы приняли."),
        }
        widgets = {"about": forms.Textarea(attrs={"rows": 5}), "contact": forms.TextInput(attrs={"placeholder": "+992 …"})}

    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["city"].queryset = City.objects.filter(country__is_active=True)
        self.fields["city"].label_from_instance = lambda city: city.get_name(language)
        if self.instance.pk:  # условия человек уже принял
            del self.fields["adult"], self.fields["free"]

    def clean_about(self):
        return _clean_about(self.cleaned_data["about"])

    def clean_languages(self):
        languages = self.cleaned_data["languages"]
        if any(find_forbidden_words(languages, code) for code in FORBIDDEN_WORDS):
            raise forms.ValidationError(_("Уберите грубые слова."))
        return languages

    def clean_contact(self):
        return clean_contact(self.cleaned_data["contact"])

    def save(self, owner):
        host = self.instance
        host.owner = owner
        if not host.pk or CHECKED & set(self.changed_data):
            host.moderation_status = Host.ModerationStatus.PENDING
        host.save()
        return host


class StayRequestForm(forms.ModelForm):
    adult = forms.BooleanField(label=ADULT)

    class Meta:
        model = StayRequest
        fields = ["name", "arrive", "nights", "people", "message", "contact"]
        labels = {
            "name": _("Как вас зовут"), "arrive": _("Когда приедете"), "nights": _("Сколько ночей"), "people": _("Сколько вас"),
            "message": _("Расскажите о себе"), "contact": _("Телефон, email или Telegram"),
        }
        help_texts = {
            "nights": _("0, если хотите только познакомиться."),
            "contact": _("Хозяин увидит его, только если согласится вас принять."),
        }
        widgets = {
            "arrive": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), "message": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, host, **kwargs):
        super().__init__(*args, **kwargs)
        self.host = host
        if Host.Offer.BED not in host.offers:
            self.fields["nights"].widget = forms.HiddenInput()
            self.fields["nights"].initial = 0

    def clean_arrive(self):
        date, today = self.cleaned_data["arrive"], timezone.localdate()
        if not today <= date <= today + timedelta(days=365):
            raise forms.ValidationError(_("Выберите дату в ближайший год."))
        return date

    def clean_nights(self):
        return self.cleaned_data["nights"] if Host.Offer.BED in self.host.offers else 0

    def clean_people(self):
        if self.cleaned_data["people"] > self.host.guests_max:
            raise forms.ValidationError(_("Хозяин принимает не больше %s гостей.") % self.host.guests_max)
        return self.cleaned_data["people"]

    def clean_message(self):
        return _clean_about(self.cleaned_data["message"])

    def clean_contact(self):
        return clean_contact(self.cleaned_data["contact"])


class ReviewForm(forms.ModelForm):
    is_good = forms.TypedChoiceField(
        label=_("Как всё прошло"), choices=[("1", _("Хорошо")), ("0", _("Были проблемы"))], coerce=lambda value: value == "1",
        widget=forms.RadioSelect,
    )

    class Meta:
        model = StayReview
        fields = ["is_good", "text"]
        labels = {"text": _("Что стоит знать другим?")}
        widgets = {"text": forms.Textarea(attrs={"rows": 4})}

    def clean_text(self):
        text = self.cleaned_data["text"]
        if any(find_forbidden_words(text, code) for code in FORBIDDEN_WORDS):
            raise forms.ValidationError(_("Уберите грубые слова."))
        return text


class ReportForm(forms.ModelForm):
    class Meta:
        model = StayReport
        fields = ["text"]
        labels = {"text": _("Что случилось")}
        widgets = {"text": forms.Textarea(attrs={"rows": 5})}
