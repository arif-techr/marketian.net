"""
The fallback URL set: what a host that is neither site gets (see product/hosts.py).
The real pages are in backoffice/urls.py (admin host) and portal/urls.py (client host).
"""

from django.urls import path

from dashboard.views import healthz

urlpatterns = [
    path("healthz", healthz),
]
