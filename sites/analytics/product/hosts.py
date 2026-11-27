"""
One project, two sites, told apart by host name:

- a host in ADMIN_HOSTS (admin.marketian.net) gets the back office pages (backoffice/urls.py),
- a host in PORTAL_HOSTS (analytics.marketian.net) gets the client pages (portal/urls.py).

Each site only has its own URLs, so a back office address typed on the client site is a plain
404, and the other way round. Any other host (the container's health check on 127.0.0.1) keeps
the fallback set in product/urls.py: the health check and nothing else.
"""

from django.conf import settings
from django.http.request import split_domain_port

ADMIN, PORTAL = "admin", "portal"
URLCONFS = {ADMIN: "backoffice.urls", PORTAL: "portal.urls"}


def panel_for(host):
    """Which site a host name belongs to: "admin", "portal" or None."""
    domain = split_domain_port(host.lower())[0]
    if domain in settings.ADMIN_HOSTS:
        return ADMIN
    if domain in settings.PORTAL_HOSTS:
        return PORTAL
    return None


class HostUrlconfMiddleware:
    """Sets request.panel and, for one of our two hosts, request.urlconf (Django then resolves
    and reverses URLs against that set for the whole request)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.panel = panel_for(request.get_host())
        if request.panel:
            request.urlconf = URLCONFS[request.panel]
        return self.get_response(request)
