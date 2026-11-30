"""
One pagination rule for every table in the system: rules.page_size() rows a page, never more than 30.
Filters stay in the URL when a user moves between pages; each table uses its own page parameter
("page", "consents_page", ...) so several tables on one screen page independently.
"""
from django.core.paginator import Paginator

import rules


def paginate(request, queryset, param="page"):
    return Paginator(queryset, rules.page_size()).get_page(request.GET.get(param))


def keep_query(request):
    """The current filters with every page number removed, for the Previous and Next links."""
    query = request.GET.copy()
    for key in list(query.keys()):
        if key == "page" or key.endswith("_page"):
            query.pop(key)
    return query.urlencode()
