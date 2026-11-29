"""Tailwind styling for every form. Forms inherit TailwindFormMixin so inputs look the same everywhere."""
from django import forms

INPUT = ("w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 "
         "placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-teal-500 focus:border-teal-500")
CHECK = "h-4 w-4 rounded border-slate-300 text-teal-600 focus:ring-teal-500"


class TailwindFormMixin:
    """Adds Tailwind classes to every widget. Put it first in the class bases."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple)):
                css = CHECK
            elif isinstance(widget, forms.RadioSelect):
                css = CHECK
            else:
                css = INPUT
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css}".strip()
