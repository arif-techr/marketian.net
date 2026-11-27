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
