from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import REDIRECT_FIELD_NAME
from django.contrib.auth import logout as auth_logout
from django.shortcuts import redirect, render
from django.urls import reverse

from dashboard.admin_signin import admin_login

from .base import is_staff, no_access, staff_required


@staff_required
def home(request):
    return render(request, "backoffice/home.html")


def signin(request):
    """The staff sign-in page: the shared admin sign-in (one button, the Marketian account),
    landing on the back office afterwards instead of Django's own /admin/."""
    if request.user.is_authenticated and not is_staff(request.user):
        return no_access(request)
    if request.method == "GET" and REDIRECT_FIELD_NAME not in request.GET:
        return redirect(f"{reverse('signin')}?{urlencode({REDIRECT_FIELD_NAME: reverse('home')})}")
    return admin_login(request)


def signout(request):
    """Sign out here and of the Marketian account, then come back to the sign-in page."""
    auth_logout(request)
    back = request.build_absolute_uri(reverse("home"))
    return redirect(f"{settings.ACCOUNTS_URL}/accounts/logout/?{urlencode({'next': back})}")
