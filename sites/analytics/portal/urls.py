"""
The pages of analytics.marketian.net (the client site). Used as the whole URL set for that
host (product/hosts.py). There is no sign-up and no Marketian account sign-in here: clients are
created by the owner in the back office.
"""

from django.urls import path

from dashboard.views import healthz

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.login, name="login"),
    path("healthz", healthz),
]
