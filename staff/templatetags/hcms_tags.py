from django import template

register = template.Library()


@register.filter
def get_item(mapping, key):
    """Look up a key in a dict from a template (for example tab counts)."""
    try:
        return mapping.get(key, 0)
    except AttributeError:
        return ""
