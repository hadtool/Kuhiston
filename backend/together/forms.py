from django import forms
from django.utils.translation import gettext_lazy as _

from chat.service import check_public_text
from trips.service import MAX_DAYS

from .models import SKIP, WANT


class BallotForm(forms.Form):
    PACES = [("relaxed", _("Спокойный")), ("normal", _("Обычный")), ("intense", _("Насыщенный"))]
    MARKS = [(WANT, _("Хочу")), (0, _("Всё равно")), (SKIP, _("Не хочу"))]

    name = forms.CharField(label=_("Ваше имя"), max_length=30)
    days = forms.IntegerField(label=_("Сколько дней"), min_value=1, max_value=MAX_DAYS)
    pace = forms.ChoiceField(label=_("Темп"), choices=PACES, widget=forms.RadioSelect)

    def __init__(self, *args, places, **kwargs):
        super().__init__(*args, **kwargs)
        self.places = places
        for place in places:
            self.fields[f"place-{place.pk}"] = forms.TypedChoiceField(
                choices=self.MARKS, coerce=int, widget=forms.RadioSelect, required=False, empty_value=0, initial=0,
            )

    def clean_name(self):
        return check_public_text(self.cleaned_data["name"])

    def marks(self):
        found = {str(place.pk): self.cleaned_data[f"place-{place.pk}"] for place in self.places}
        return {pk: mark for pk, mark in found.items() if mark}

    def rows(self):
        return [(place, self[f"place-{place.pk}"]) for place in self.places]
