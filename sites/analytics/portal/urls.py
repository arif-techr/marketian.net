"""
The pages of analytics.marketian.net (the client site). Used as the whole URL set for that
host (product/hosts.py). There is no sign-up, no password reset by email and no Marketian account
sign-in here: clients are created by the owner in the back office, who also sets a new password
when one is forgotten.

Only the login page answers signed out; every other page is behind portal.auth.client_required.
"""

from django.urls import path

from dashboard.views import healthz

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.login, name="login"),
    path("logout/", views.logout, name="logout"),
    path("reports/<slug:slug>/", views.report, name="report"),
    path("reports/<slug:slug>/download.csv", views.report_csv, name="report_csv"),
    path("live/", views.live_clicks, name="live"),
    path("live/table/", views.live_table, name="live_table"),
    path("profile/", views.profile, name="profile"),
    path("healthz", healthz),
]
