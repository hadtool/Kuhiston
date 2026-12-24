from django import forms
from django.utils.translation import gettext_lazy as _

from chat.service import check_public_text
from kuhiston.geo import parse_pair
from places.models import Place

from .models import Responder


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
