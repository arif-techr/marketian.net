from datetime import date
from decimal import Decimal
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.shortcuts import render
from django.urls import reverse


def is_staff(user):
    return user.is_authenticated and user.is_active and user.is_staff


def no_access(request):
    """Signed in with a Marketian account that is not on the ADMIN_EMAILS list."""
    return render(request, "backoffice/no_access.html", status=403)


def staff_required(view):
    """Goes on every back office page. Signed-out visitors are sent to the sign-in page; a
    signed-in account that isn't staff gets 403 and never sees a page."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse("signin"))
        if not is_staff(request.user):
            return no_access(request)
        return view(request, *args, **kwargs)

    return wrapper


def reload_part(field, address, part, include=None):
    """Makes a dropdown fetch its page again when it changes and swap in one part of it (htmx):
    the part with the fields that depend on the dropdown. The rest of the form is left alone.
    `include` names other inputs whose values go along (a CSS selector)."""
    field.widget.attrs.update({"hx-get": address, "hx-target": part, "hx-select": part, "hx-swap": "outerHTML"})
    if include:
        field.widget.attrs["hx-include"] = include


def shown(key, value):
    """A cell of the table as the page writes it."""
    if value is None or value == "":
        return "–"
    if key == "ctr":
        return f"{value * 100:.2f}%"
    if key in ("cost", "cpc"):
        return f"{value:,.2f}"
    if isinstance(value, Decimal):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, date):
        return f"{value.day} {value:%b %Y}"
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)
