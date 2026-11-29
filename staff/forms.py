from django import forms

from core.forms import TailwindFormMixin
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password

import rules

from .models import Department


class LoginForm(TailwindFormMixin, forms.Form):
    email = forms.EmailField(widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class OtpForm(TailwindFormMixin, forms.Form):
    code = forms.CharField(min_length=6, max_length=6, label="Code",
                           widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code",
                                                         "autofocus": True}))


class RegistrationForm(TailwindFormMixin, forms.Form):
    """Five fields. Role, department and employee ID are assigned by an administrator on approval."""
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput)

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            raise forms.ValidationError("The two passwords do not match.")
        if p1:
            validate_password(p1)
        return cleaned


class ApproveForm(TailwindFormMixin, forms.Form):
    roles = forms.MultipleChoiceField(choices=rules.role_choices, widget=forms.CheckboxSelectMultiple,
                                      help_text="The first role you tick sets the employee ID.")
    primary_department = forms.ModelChoiceField(queryset=Department.objects.all())
    extra_departments = forms.ModelMultipleChoiceField(queryset=Department.objects.all(), required=False,
                                                       widget=forms.CheckboxSelectMultiple)
    starts_on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
    ends_on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)

    def clean_roles(self):
        return list(self.cleaned_data["roles"])


class StyledPasswordChangeForm(TailwindFormMixin, PasswordChangeForm):
    pass


class ReasonForm(TailwindFormMixin, forms.Form):
    reason = forms.CharField(max_length=255)


class GrantRoleForm(TailwindFormMixin, forms.Form):
    role = forms.ChoiceField(choices=rules.role_choices)
    starts_on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    ends_on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
