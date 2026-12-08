from django import forms
from django.contrib.auth import get_user_model

from .models import Mission, MissionAssignment


class MissionForm(forms.ModelForm):
    class Meta:
        model = Mission
        fields = ["code", "name", "objective", "satellite", "status", "start_time", "end_time"]
        widgets = {
            "objective": forms.Textarea(attrs={"rows": 3}),
            "start_time": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "end_time": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        }

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for f in ("start_time", "end_time"):
            self.fields[f].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()

    def clean(self):
        c = super().clean()
        s, e = c.get("start_time"), c.get("end_time")
        if s and e and e <= s:
            self.add_error("end_time", "End time must be after the start time.")
        if c.get("status") in ("COMPLETED", "ABORTED") and not e:
            self.add_error("end_time", "A completed or aborted mission needs an end time.")
        return c


class AssignmentForm(forms.ModelForm):
    class Meta:
        model = MissionAssignment
        fields = ["user", "duty"]

    def __init__(self, *a, mission=None, **k):
        super().__init__(*a, **k)
        self.mission = mission
        self.fields["user"].queryset = get_user_model().objects.filter(is_active=True).order_by("username")

    def clean_user(self):
        u = self.cleaned_data["user"]
        if self.mission and MissionAssignment.objects.filter(mission=self.mission, user=u).exists():
            raise forms.ValidationError("This user is already assigned.")
        return u
