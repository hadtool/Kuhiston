from datetime import timedelta

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from chat.service import check_public_text
from kuhiston.geo import parse_pair
from places.models import Place

from .models import Responder, SafeReturn


class CheckinForm(forms.Form):
    place = forms.ModelChoiceField(label=_("Где вы"), queryset=Place.objects.none(), required=False, empty_label=_("Выберите место"))
    is_public = forms.BooleanField(
        label=_("Посчитать меня на общей карте, без имени"), required=False, initial=True,
    )
    point = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["place"].queryset = Place.objects.published().order_by(f"name_{language}", "name_ru")
        self.fields["place"].label_from_instance = lambda place: place.get_name(language)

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
        if not self.errors and not cleaned.get("place") and not cleaned.get("point"):
            raise forms.ValidationError(_("Выберите место или добавьте точку с телефона."))
        return cleaned


class ResponderForm(forms.ModelForm):
    hours = forms.TypedChoiceField(label=_("Сколько времени готовы отвечать"), choices=Responder.HOURS, coerce=int, initial=24)

    class Meta:
        model = Responder
        fields = ["place", "when", "note"]
        labels = {"place": _("О каком месте"), "when": _("Когда вы там"), "note": _("Что можете рассказать")}
        help_texts = {"note": _("Например: дорога сухая, вода тёплая, пришлю фото озера. Без имён и телефонов.")}
        widgets = {"when": forms.RadioSelect}

    def __init__(self, *args, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["place"].queryset = Place.objects.published().order_by(f"name_{language}", "name_ru")
        self.fields["place"].label_from_instance = lambda place: place.get_name(language)
        self.fields["place"].empty_label = _("Выберите место")
        self.fields["when"].choices = Responder.When.choices

    def clean_note(self):
        return check_public_text(self.cleaned_data["note"])


class SafeReturnForm(forms.ModelForm):
    class Meta:
        model = SafeReturn
        fields = ["route", "due_at", "signs"]
        labels = {
            "route": _("Куда идёте и какой дорогой"), "due_at": _("До какого времени отметитесь, по Душанбе"),
            "signs": _("Что поможет вас найти"),
        }
        help_texts = {
            "route": _("Например: из Артуча на Куликалонские озёра, ночёвка у озера Бибиджаннат, обратно той же тропой."),
            "due_at": _("С запасом: в горах всё занимает больше времени, а связи может не быть."),
            "signs": _("Сколько вас, цвет куртки и палатки, номер машины, телефон гида."),
        }
        widgets = {
            "route": forms.Textarea(attrs={"rows": 3}), "signs": forms.Textarea(attrs={"rows": 2}),
            "due_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        }

    def clean_due_at(self):
        due, now = self.cleaned_data["due_at"], timezone.now()
        if due < now + timedelta(minutes=30):
            raise forms.ValidationError(_("Это время уже почти наступило. Выберите более позднее."))
        if due > now + SafeReturn.MAX_AHEAD:
            raise forms.ValidationError(_("Можно выбрать не больше чем на 30 дней вперёд."))
        return due
