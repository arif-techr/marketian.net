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

# The ids in these addresses each have their own name (company_id, rule_id...): the tests use
# the names to open every page.
urlpatterns = [
    path("", views.home, name="home"),

    path("companies/", views.company_list, name="companies"),
    path("companies/add/", views.company_edit, name="company_add"),
    path("companies/<int:company_id>/", views.company, name="company"),
    path("companies/<int:company_id>/edit/", views.company_edit, name="company_edit"),

    path("services/", views.service_list, name="services"),
    path("services/add/", views.service_edit, name="service_add"),
    path("services/<int:service_id>/edit/", views.service_edit, name="service_edit"),

    path("campaigns/", views.campaign_list, name="campaigns"),
    path("campaigns/assign/", views.campaigns_assign, name="campaigns_assign"),
    path("assignments/", views.assignment_list, name="assignments"),
    path("assignments/add/", views.assignment_edit, name="assignment_add"),
    path("assignments/<int:rule_id>/edit/", views.assignment_edit, name="assignment_edit"),
    path("assignments/<int:rule_id>/delete/", views.assignment_delete, name="assignment_delete"),

    path("reports/", views.report_list, name="reports"),
    path("reports/add/", views.report_edit, name="report_add"),
    path("reports/<int:report_id>/edit/", views.report_edit, name="report_edit"),
    path("reports/<int:report_id>/view/", views.report_view, name="report_view"),

    path("live-links/", views.live_link_list, name="live_links"),
    path("live-links/add/", views.live_link_edit, name="live_link_add"),
    path("live-links/<int:link_id>/edit/", views.live_link_edit, name="live_link_edit"),
    path("live-links/<int:link_id>/delete/", views.live_link_delete, name="live_link_delete"),

    path("client-users/", views.client_user_list, name="client_users"),
    path("client-users/add/", views.client_user_edit, name="client_user_add"),
    path("client-users/<int:user_id>/edit/", views.client_user_edit, name="client_user_edit"),
    path("client-users/<int:user_id>/password/", views.client_user_password, name="client_user_password"),
    path("client-users/<int:user_id>/deactivate/", views.client_user_deactivate, name="client_user_deactivate"),
    path("client-users/<int:user_id>/activate/", views.client_user_activate, name="client_user_activate"),

    path("data-sources/", views.source_list, name="sources"),
    path("data-sources/add/", views.source_edit, name="source_add"),
    path("data-sources/<int:source_id>/edit/", views.source_edit, name="source_edit"),
    path("data-sources/<int:source_id>/feed/", views.source_feed, name="source_feed"),
    path("data-sources/extension.zip", views.extension_download, name="extension_download"),
    # Where the Google Ads script posts. Opened by the feed's key, not by a staff sign-in, and
    # without a name: every named page here is staff only (the tests check them all).
    path("ingest/google-ads/", views.google_ads_ingest),
    path("ingest/csv/", views.csv_ingest),  # the browser plugin

    path("uploads/", views.upload_list, name="uploads"),
    path("uploads/add/", views.upload_add, name="upload_add"),
    path("uploads/<int:upload_id>/", views.upload, name="upload"),
    path("uploads/<int:upload_id>/import/", views.upload_import, name="upload_import"),

    path("admin-signin/", views.signin, name="signin"),
    path("signout/", views.signout, name="signout"),
    path("healthz", healthz),
    path("accounts/", include("allauth.urls")),
    path("admin/", admin.site.urls),
]
