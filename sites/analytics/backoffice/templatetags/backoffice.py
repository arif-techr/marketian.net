from django import template

register = template.Library()

# Which sidebar link is lit for a page, from the start of the page's URL name (backoffice/urls.py).
# Assignments are part of Campaigns.
SECTIONS = (
    ("compan", "companies"),
    ("service", "services"),
    ("campaign", "campaigns"),
    ("assignment", "campaigns"),
    ("report", "reports"),
    ("client_user", "client_users"),
    ("source", "sources"),
    ("upload", "uploads"),
)


@register.filter
def section(url_name):
    """The sidebar section a page belongs to: "company_edit" → "companies"."""
    for start, name in SECTIONS:
        if (url_name or "").startswith(start):
            return name
    return "home"
