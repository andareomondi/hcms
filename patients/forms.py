from django import forms

import rules


INPUT_CLASS = "w-full border border-slate-300 rounded-xl px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"


def style(form):
    """Every field gets the same input style as the rest of the system."""
    for field in form.fields.values():
        if not isinstance(field.widget, (forms.CheckboxInput,)):
            field.widget.attrs.setdefault("class", INPUT_CLASS)
    return form


def choices(name, blank=False):
    items = list(rules.catalogue(name).items())
    return ([("", "---------")] if blank else []) + items


class RegisterForm(forms.Form):
    first_name = forms.CharField(max_length=100)
    last_name = forms.CharField(max_length=100)
    sex = forms.ChoiceField()
    date_of_birth = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    national_id = forms.CharField(max_length=40, required=False)
    birth_certificate = forms.CharField(max_length=40, required=False)
    passport = forms.CharField(max_length=40, required=False)
    phone = forms.CharField(max_length=20, required=False)
    consent_name = forms.CharField(max_length=150, required=False, label="Name of person giving consent")
    consent_relationship = forms.ChoiceField(required=False)
    consent_identification = forms.CharField(max_length=80, required=False, label="Their identification")
    override = forms.BooleanField(required=False, label="This is not them")
    override_reason = forms.CharField(max_length=300, required=False, label="Why this is a different person")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sex"].choices = choices("PATIENT_SEXES", blank=True)
        self.fields["consent_relationship"].choices = choices("CONSENT_RELATIONSHIPS", blank=True)
        style(self)

    def clean(self):
        data = super().clean()
        if data.get("override") and not (data.get("override_reason") or "").strip():
            self.add_error("override_reason", "Say why this is a different person.")
        return data


class ProfileForm(forms.Form):
    first_name = forms.CharField(max_length=100)
    last_name = forms.CharField(max_length=100)
    sex = forms.ChoiceField()
    date_of_birth = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    reason = forms.CharField(max_length=300)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sex"].choices = choices("PATIENT_SEXES")


class IdentifierForm(forms.Form):
    kind = forms.ChoiceField()
    value = forms.CharField(max_length=40)
    reason = forms.CharField(max_length=300)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = choices("PATIENT_IDENTIFIER_KINDS")


class PhoneForm(forms.Form):
    value = forms.CharField(max_length=20)
    reason = forms.CharField(max_length=300)


class StatusForm(forms.Form):
    status = forms.ChoiceField()
    reason = forms.CharField(max_length=300)

    def __init__(self, *args, can_void=False, **kwargs):
        super().__init__(*args, **kwargs)
        options = choices("PATIENT_STATUSES")
        if not can_void:
            options = [o for o in options if o[0] != "VOIDED"]
        self.fields["status"].choices = options


class ReasonForm(forms.Form):
    reason = forms.CharField(max_length=300)


class AllergyForm(forms.Form):
    substance = forms.CharField(max_length=120)
    category = forms.ChoiceField()
    severity = forms.ChoiceField()
    reaction = forms.CharField(max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = choices("ALLERGY_CATEGORIES")
        self.fields["severity"].choices = choices("ALLERGY_SEVERITIES")


class AllergyStatusForm(forms.Form):
    allergy_id = forms.UUIDField()
    status = forms.ChoiceField()
    reason = forms.CharField(max_length=300)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = choices("ALLERGY_STATUSES")


class ConsentForm(forms.Form):
    given_by_name = forms.CharField(max_length=150)
    relationship = forms.ChoiceField()
    identification = forms.CharField(max_length=80)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["relationship"].choices = choices("CONSENT_RELATIONSHIPS")


class DeathForm(forms.Form):
    deceased_on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    place = forms.CharField(max_length=150, required=False)
    cause = forms.CharField(max_length=300, required=False)


class DuplicateReviewForm(forms.Form):
    note = forms.CharField(max_length=500)


class RelationshipForm(forms.Form):
    full_name = forms.CharField(max_length=150)
    relation = forms.ChoiceField(choices=[("SPOUSE", "Spouse"), ("PARENT", "Parent"), ("CHILD", "Child"),
                                          ("SIBLING", "Sibling"), ("GUARDIAN", "Guardian"), ("OTHER", "Other")])
    phone = forms.CharField(max_length=20, required=False)
    next_of_kin = forms.BooleanField(required=False)

