from django import forms

from .forms import TailwindFormMixin


class EmailPasswordForm(TailwindFormMixin, forms.Form):
    password = forms.CharField(label="Mail account app password", widget=forms.PasswordInput(render_value=False),
                               strip=True, max_length=255)
