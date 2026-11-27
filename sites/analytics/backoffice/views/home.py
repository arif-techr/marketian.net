from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import REDIRECT_FIELD_NAME
from django.contrib.auth import logout as auth_logout
from django.shortcuts import redirect, render
from django.urls import reverse

from core.models import Campaign, ClientUser, Company, Report, Service
from dashboard.admin_signin import admin_login

from .base import is_staff, no_access, staff_required
from .sources import sources_with_state

UNASSIGNED_SHOWN = 10


@staff_required
def home(request):
    """The dashboard: how much there is of everything, the campaigns still waiting for a
    company, and whether every data source is still bringing numbers in."""
    waiting = Campaign.objects.filter(service=None)
    counts = {
        "companies": Company.objects.count(),
        "services": Service.objects.count(),
        "campaigns": Campaign.objects.count(),
        "unassigned": waiting.count(),
        "reports": Report.objects.count(),
        "users": ClientUser.objects.count(),
    }
    context = {
        "counts": counts,
        "shared_reports": Report.objects.filter(is_shared=True).count(),
        "active_users": ClientUser.objects.filter(is_active=True).count(),
        "unassigned": waiting.select_related("source").order_by("name", "pk")[:UNASSIGNED_SHOWN],
        "unassigned_shown": UNASSIGNED_SHOWN,
        "sources": sources_with_state(),
    }
    return render(request, "backoffice/home.html", context)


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
