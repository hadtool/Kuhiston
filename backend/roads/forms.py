from datetime import timedelta

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import FRESH_DAYS, RoadReport


class RoadReportForm(forms.ModelForm):
    class Meta:
        model = RoadReport
        fields = ["segment", "status", "travelled_on", "comment"]
        labels = {
            "segment": _("Участок"),
            "status": _("Как дорога"),
            "travelled_on": _("Когда вы там ехали"),
            "comment": _("Что важно знать: ремонт, снег, броды, часы перекрытия"),
        }
        widgets = {
            "travelled_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "comment": forms.Textarea(attrs={"rows": 3, "maxlength": 500}),
        }

    def __init__(self, *args, segments, language, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["segment"].queryset = segments
        self.fields["segment"].label_from_instance = lambda segment: segment.get_name(language)
        self.fields["travelled_on"].initial = timezone.localdate

    def clean_travelled_on(self):
        day = self.cleaned_data["travelled_on"]
        today = timezone.localdate()
        if day > today:
            raise forms.ValidationError(_("Этот день ещё не наступил."))
        if day < today - timedelta(days=FRESH_DAYS):
            raise forms.ValidationError(_("Пишите о поездках за последние две недели: дороги быстро меняются."))
        return day
