from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import RideReport, fresh_since


class RideReportForm(forms.ModelForm):
    class Meta:
        model = RideReport
        fields = ["line", "travelled_on", "vehicle", "price", "departure", "hours", "waited", "comment"]
        labels = {
            "line": _("Направление"), "travelled_on": _("Когда вы там ехали"), "vehicle": _("На чём ехали"),
            "price": _("Сколько отдали за одно место, в валюте страны"), "departure": _("Где садились"),
            "hours": _("Часов в пути"), "waited": _("Сколько ждали, пока машина наберётся, мин"), "comment": _("Комментарий"),
        }
        help_texts = {"departure": _("Рынок, автостанция или улица. Имена и телефоны водителей не пишите.")}
        widgets = {
            "travelled_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "hours": forms.NumberInput(attrs={"step": "0.5"}), "comment": forms.Textarea(attrs={"rows": 2, "maxlength": 500}),
        }

    def __init__(self, *args, lines, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["line"].queryset = lines
        self.fields["line"].label_from_instance = lambda line: line.get_name(language)
        self.fields["travelled_on"].initial = timezone.localdate

    def clean_travelled_on(self):
        day = self.cleaned_data["travelled_on"]
        if day > timezone.localdate():
            raise forms.ValidationError(_("Этот день ещё не наступил."))
        if day < fresh_since():
            raise forms.ValidationError(_("Пишите о поездках за последние полгода: цены меняются."))
        return day
