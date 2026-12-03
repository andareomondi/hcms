from django import forms

from core.forms import TailwindFormMixin
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password

import rules

from .models import Department


class LoginForm(TailwindFormMixin, forms.Form):
    email = forms.EmailField(widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class RegistrationForm(TailwindFormMixin, forms.Form):
    """Five fields. Role, department and employee ID are assigned by an administrator on approval."""
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    national_id = forms.CharField(label="National ID number", max_length=12,
                                  help_text="Required. Stored encrypted and used to verify your identity.")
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
    second_approver = forms.CharField(label="Second approver's employee ID", max_length=30,
                                      help_text="Another person who can assign roles must confirm this change.")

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


class StaffDocumentForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        from .models import StaffDocument
        model = StaffDocument
        fields = ["kind", "title", "file", "expires_on"]
        widgets = {"expires_on": forms.DateInput(attrs={"type": "date"})}

    def clean_file(self):
        f = self.cleaned_data["file"]
        if f.size > 10 * 1024 * 1024:
            raise forms.ValidationError("The file is larger than 10 MB.")
        if not f.name.lower().endswith((".pdf", ".jpg", ".jpeg", ".png")):
            raise forms.ValidationError("Upload a PDF, JPG or PNG file.")
        return f

