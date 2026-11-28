"""The pages of the back office, one file per sidebar section. Every page is wrapped in
staff_required (base.py); backoffice/tests.py checks that for every URL name."""

from .campaigns import assignment_delete, assignment_edit, assignment_list, campaign_list, campaigns_assign
from .client_users import client_user_activate, client_user_deactivate, client_user_edit, client_user_list, client_user_password
from .companies import company, company_edit, company_list, service_edit, service_list
from .feeds import csv_ingest, extension_download, google_ads_ingest, source_feed
from .home import home, signin, signout
from .live import live_link_delete, live_link_edit, live_link_list
from .reports import report_edit, report_list, report_view
from .sources import source_edit, source_list
from .uploads import upload, upload_add, upload_import, upload_list

__all__ = [
    "assignment_delete", "assignment_edit", "assignment_list", "campaign_list", "campaigns_assign",
    "client_user_activate", "client_user_deactivate", "client_user_edit", "client_user_list", "client_user_password",
    "company", "company_edit", "company_list", "service_edit", "service_list",
    "csv_ingest", "extension_download", "google_ads_ingest", "source_feed",
    "home", "signin", "signout",
    "live_link_delete", "live_link_edit", "live_link_list",
    "report_edit", "report_list", "report_view",
    "source_edit", "source_list",
    "upload", "upload_add", "upload_import", "upload_list",
]
