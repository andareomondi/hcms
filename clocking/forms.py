from django import forms

from core.forms import TailwindFormMixin

from .models import Location, Level, Site


class LocationForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = Location
        fields = ["site", "level", "parent", "department", "kind", "name", "code", "capacity", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["parent"].queryset = Location.current.all()

    def clean_capacity(self):
        value = self.cleaned_data["capacity"]
        if value < 1:
            raise forms.ValidationError("Capacity must be at least 1.")
        return value


class SiteForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = Site
        fields = ["name", "code"]


class LevelForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = Level
        fields = ["site", "name", "order"]
