"""
The pages of admin.marketian.net (the back office). Used as the whole URL set for that host
(product/hosts.py), so the names here have no prefix: {% url 'home' %}.
Every view except the sign-in page and the health check is staff only (views/base.py).
"""

from django.contrib import admin
from django.urls import include, path

from dashboard.admin_signin import admin_login
from dashboard.views import healthz

from . import views

# Django's own admin pages sign in with the Marketian account too (no admin password).
admin.site.login = admin_login
admin.site.site_header = admin.site.site_title = "Marketian Admin"

urlpatterns = [
    path("", views.home, name="home"),
    path("admin-signin/", views.signin, name="signin"),
    path("signout/", views.signout, name="signout"),
    path("healthz", healthz),
    path("accounts/", include("allauth.urls")),
    path("admin/", admin.site.urls),
]
