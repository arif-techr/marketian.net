import shutil
import tempfile
from datetime import timedelta
from types import SimpleNamespace

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Campaign, ClientUser, Company, DataSource, LiveLink, MatchRule, MetricRow, Report, ReportAccess, Service, Upload
from core.tests import factories

User = get_user_model()

ADMIN = "admin.marketian.net"
PORTAL = "analytics.marketian.net"
# The tests name their own hosts, so a local .env (admin.localhost) can't change the outcome.
two_hosts = override_settings(
    ADMIN_HOSTS=[ADMIN], PORTAL_HOSTS=[PORTAL], ALLOWED_HOSTS=[ADMIN, PORTAL, "localhost"],
    ACCOUNTS_URL="https://accounts.marketian.net",
)
# Uploaded files of the tests go to a folder of their own, removed when the tests are done.
UPLOADS = tempfile.mkdtemp(prefix="analytics-test-uploads-")
uploads_kept_apart = override_settings(MEDIA_ROOT=UPLOADS)


def tearDownModule():
    shutil.rmtree(UPLOADS, ignore_errors=True)


@two_hosts
class BackofficeHostTests(TestCase):
    """admin.marketian.net: the back office, for staff only."""

    def setUp(self):
        self.client = Client(headers={"host": ADMIN})

    def test_signed_out_visitors_are_sent_to_the_staff_sign_in(self):
        response = self.client.get("/")
        self.assertRedirects(response, "/admin-signin/?next=/", fetch_redirect_response=False)

    def test_the_sign_in_page_has_the_marketian_button_and_no_password(self):
        response = self.client.get("/admin-signin/", {"next": "/"})
        self.assertContains(response, "Continue with Marketian account")
        self.assertContains(response, "/accounts/oidc/marketian/login/")
        self.assertNotContains(response, 'type="password"')

    def test_the_sign_in_page_lands_on_the_back_office_by_default(self):
        self.assertRedirects(self.client.get("/admin-signin/"), "/admin-signin/?next=%2F", fetch_redirect_response=False)

    def test_a_signed_in_account_that_is_not_staff_gets_403(self):
        self.client.force_login(User.objects.create_user("jane", "jane@example.com"))
        response = self.client.get("/")
        self.assertContains(response, "has no access", status_code=403)
        self.assertContains(response, "/signout/", status_code=403)
        self.assertEqual(self.client.get("/admin-signin/", {"next": "/"}).status_code, 403)

    def test_staff_see_the_back_office(self):
        self.client.force_login(User.objects.create_user("owner", "owner@marketian.net", is_staff=True))
        response = self.client.get("/")
        self.assertContains(response, "Marketian Admin")
        self.assertContains(response, 'class="badge-panel">Admin<')
        self.assertRedirects(self.client.get("/admin-signin/", {"next": "/"}), "/", fetch_redirect_response=False)

    def test_sign_out_also_signs_out_of_the_marketian_account(self):
        self.client.force_login(User.objects.create_user("owner", "owner@marketian.net", is_staff=True))
        response = self.client.get("/signout/")
        self.assertTrue(response["Location"].startswith("https://accounts.marketian.net/accounts/logout/?next="))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_client_pages_do_not_exist_here(self):
        self.assertEqual(self.client.get("/login/").status_code, 404)

    def test_health_check(self):
        self.assertEqual(self.client.get("/healthz").status_code, 200)


@two_hosts
class OtherHostTests(TestCase):
    def test_a_host_that_is_not_ours_is_refused(self):
        response = Client(headers={"host": "evil.example"}).get("/")
        self.assertIn(response.status_code, (400, 404))

    def test_an_allowed_host_that_is_neither_site_only_answers_the_health_check(self):
        # The container's own health check calls 127.0.0.1 / localhost.
        client = Client(headers={"host": "localhost"})
        self.assertEqual(client.get("/healthz").status_code, 200)
        for path in ("/", "/login/", "/admin-signin/", "/admin/", "/accounts/login/"):
            self.assertEqual(client.get(path).status_code, 404, path)

    def test_host_names_are_matched_whatever_the_case_or_port(self):
        self.assertEqual(Client(headers={"host": "Admin.Marketian.net:443"}).get("/healthz").status_code, 200)
        self.assertEqual(Client(headers={"host": "Admin.Marketian.net:443"}).get("/").status_code, 302)

    def test_cookies_belong_to_one_host_only(self):
        # No cookie domain: a session on admin. is never sent to analytics., and the other way round.
        self.assertIsNone(settings.SESSION_COOKIE_DOMAIN)
        self.assertIsNone(settings.CSRF_COOKIE_DOMAIN)

    def test_both_sites_are_allowed_hosts_by_default(self):
        from product import settings as product_settings

        for host in product_settings.ADMIN_HOSTS + product_settings.PORTAL_HOSTS:
            self.assertIn(host, product_settings.ALLOWED_HOSTS)


@two_hosts
@override_settings(ADMIN_EMAILS={"owner@marketian.net"})
class StaffSignInTests(TestCase):
    """Staff come from ADMIN_EMAILS, checked at every sign-in with the Marketian account."""

    def setUp(self):
        self.client = Client(headers={"host": ADMIN})

    def sign_in(self, email, verified=True):
        from allauth.account.signals import user_logged_in

        user = User.objects.get_or_create(username=email, defaults={"email": email})[0]
        self.client.force_login(user)
        # A Marketian sign-in: the claims are what accounts.marketian.net sent.
        login = SimpleNamespace(account=SimpleNamespace(extra_data={"userinfo": {"email": email, "email_verified": verified}}))
        user_logged_in.send(sender=User, request=None, user=user, sociallogin=login)
        user.refresh_from_db()
        return user

    def test_a_listed_email_becomes_staff_and_gets_in(self):
        self.assertTrue(self.sign_in("Owner@Marketian.net").is_staff)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_other_accounts_are_refused(self):
        self.assertFalse(self.sign_in("someone@example.com").is_staff)
        self.assertEqual(self.client.get("/").status_code, 403)

    def test_a_listed_but_unverified_email_gets_no_access(self):
        self.assertFalse(self.sign_in("owner@marketian.net", verified=False).is_staff)
        self.assertEqual(self.client.get("/").status_code, 403)


# --- The screens ------------------------------------------------------------------------------

# The only named pages that answer without a staff account: the sign-in page (which itself gives
# 403 to a signed-in account that isn't staff) and sign-out (the "no access" page links to it).
OPEN_TO_ALL = {"signin", "signout"}


def url(name, **kwargs):
    return reverse(name, urlconf="backoffice.urls", kwargs=kwargs)


def named_pages():
    """(name, the names of the ids in its address) for every named page of the back office."""
    from backoffice import urls

    return [(pattern.name, list(pattern.pattern.converters)) for pattern in urls.urlpatterns if getattr(pattern, "name", None)]


@two_hosts
class StaffOnlyTests(TestCase):
    """Every page of the back office, whatever is added later: staff only."""

    def setUp(self):
        self.client = Client(headers={"host": ADMIN})
        self.pages = [(name, url(name, **{key: 1 for key in keys})) for name, keys in named_pages() if name not in OPEN_TO_ALL]

    def test_the_loop_sees_the_screens(self):
        names = {name for name, _ in named_pages()}
        self.assertTrue(OPEN_TO_ALL <= names)
        for name in ("home", "companies", "service_add", "campaigns", "campaigns_assign", "assignment_add", "reports",
                     "client_user_password", "sources", "uploads", "upload_import"):
            self.assertIn(name, names)

    def test_an_account_that_is_not_staff_gets_403_on_every_page(self):
        self.client.force_login(User.objects.create_user("jane", "jane@example.com"))
        for name, address in self.pages:
            for send in (self.client.get, self.client.post):
                response = send(address)
                self.assertEqual(response.status_code, 403, f"{send.__name__} {name}")
                self.assertContains(response, "has no access", status_code=403)

    def test_a_signed_out_visitor_is_sent_to_the_sign_in_page_from_every_page(self):
        for name, address in self.pages:
            for send in (self.client.get, self.client.post):
                response = send(address)
                self.assertEqual(response.status_code, 302, f"{send.__name__} {name}")
                self.assertTrue(response["Location"].startswith("/admin-signin/?next="), f"{send.__name__} {name}")

    def test_a_staff_account_that_was_switched_off_gets_nothing(self):
        user = User.objects.create_user("gone", "gone@marketian.net", is_staff=True)
        self.client.force_login(user)
        User.objects.filter(pk=user.pk).update(is_active=False)
        for name, address in self.pages:
            self.assertIn(self.client.get(address).status_code, (302, 403), name)


@two_hosts
class Screens(TestCase):
    """A signed-in member of staff on admin.marketian.net."""

    def setUp(self):
        self.client = Client(headers={"host": ADMIN})
        self.staff = User.objects.create_user("owner", "owner@marketian.net", is_staff=True)
        self.client.force_login(self.staff)

    def get(self, name, data=None, **kwargs):
        return self.client.get(url(name, **kwargs), data or {})

    def post(self, name, data=None, **kwargs):
        return self.client.post(url(name, **kwargs), data or {})


class SidebarTests(Screens):
    def test_the_sidebar_has_every_section_in_order(self):
        page = self.get("home").content.decode()
        nav = page[page.index('class="side-nav"'):page.index("</nav>")]
        places = [nav.index(f">{label}<") for label in
                  ("Dashboard", "Companies", "Services", "Campaigns", "Reports", "Client users", "Data sources", "Uploads")]
        self.assertEqual(places, sorted(places))

    def test_the_section_you_are_in_is_marked(self):
        company = Company.objects.create(name="Super Star Group", slug="ssg")
        page = self.get("company_edit", company_id=company.pk).content.decode()
        self.assertEqual(page.count('aria-current="page"'), 1)
        marked = page[page.index('aria-current="page"') - 200:page.index('aria-current="page"')]
        self.assertIn(url("companies"), marked)


class CompanyTests(Screens):
    def test_an_empty_list_says_what_to_do(self):
        response = self.get("companies")
        self.assertContains(response, "No companies yet")
        self.assertContains(response, url("company_add"))
        self.assertContains(response, "Add company")

    def test_add_a_company(self):
        response = self.post("company_add", {"name": "Super Star Group", "contact_name": "Rahim", "email": "rahim@ssg.example",
                                             "phone": "01700", "address": "Dhaka", "is_active": "on"})
        company = Company.objects.get()
        self.assertRedirects(response, url("company", company_id=company.pk))
        self.assertEqual((company.name, company.slug, company.contact_name, company.is_active), ("Super Star Group", "super-star-group", "Rahim", True))
        self.assertContains(self.get("companies"), "Super Star Group")

    def test_a_name_is_needed(self):
        response = self.post("company_add", {"name": ""})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This field is required")
        self.assertFalse(Company.objects.exists())

    def test_two_companies_with_one_name_or_a_bangla_name_still_get_their_own_slug(self):
        for name in ("Acme", "Acme", "সুপার স্টার", "সুপার স্টার"):
            self.post("company_add", {"name": name, "is_active": "on"})
        slugs = list(Company.objects.values_list("slug", flat=True))
        self.assertEqual(len(slugs), 4)
        self.assertEqual(len(set(slugs)), 4)
        self.assertTrue(all(slugs))

    def test_edit_a_company(self):
        company = Company.objects.create(name="Acme", slug="acme")
        self.assertContains(self.get("company_edit", company_id=company.pk), 'value="Acme"')
        response = self.post("company_edit", {"name": "Acme Ltd", "phone": "123"}, company_id=company.pk)
        self.assertRedirects(response, url("company", company_id=company.pk))
        company.refresh_from_db()
        self.assertEqual((company.name, company.slug, company.phone, company.is_active), ("Acme Ltd", "acme", "123", False))

    def test_a_company_page_lists_its_own_services_reports_and_users(self):
        mine = factories.service("Super Star Group", title="Search ads")
        other = factories.service("Other Company", title="Other ads")
        factories.report(mine, ["campaign"], slug="ssg-campaigns")
        factories.report(other, ["campaign"], slug="other-campaigns")
        ClientUser.objects.create(company=mine.company, email="rahim@ssg.example")
        ClientUser.objects.create(company=other.company, email="karim@other.example")

        response = self.get("company", company_id=mine.company.pk)
        for shown in ("Search ads", "ssg-campaigns", "rahim@ssg.example", "Add service", "Add report", "Add client user"):
            self.assertContains(response, shown)
        for hidden in ("Other ads", "other-campaigns", "karim@other.example"):
            self.assertNotContains(response, hidden)

    def test_a_new_company_page_says_what_to_add(self):
        company = Company.objects.create(name="Acme", slug="acme")
        response = self.get("company", company_id=company.pk)
        self.assertContains(response, "No services yet")
        self.assertContains(response, f"{url('service_add')}?company={company.pk}")

    def test_a_company_that_does_not_exist_is_404(self):
        self.assertEqual(self.get("company", company_id=999).status_code, 404)


class ServiceTests(Screens):
    def setUp(self):
        super().setUp()
        self.company = Company.objects.create(name="Acme", slug="acme")

    def test_an_empty_list_says_what_to_do(self):
        response = self.get("services")
        self.assertContains(response, "No services yet")
        self.assertContains(response, url("service_add"))

    def test_the_add_page_opened_from_a_company_has_that_company_picked(self):
        response = self.get("service_add", {"company": self.company.pk})
        self.assertContains(response, f'<option value="{self.company.pk}" selected>Acme</option>', html=True)

    def test_add_a_service_under_a_company(self):
        response = self.post("service_add", {"company": self.company.pk, "kind": "meta_ads", "title": "Facebook ads", "is_active": "on"})
        self.assertRedirects(response, url("company", company_id=self.company.pk))
        service = Service.objects.get()
        self.assertEqual((service.company, service.kind, service.title), (self.company, "meta_ads", "Facebook ads"))
        self.assertContains(self.get("services"), "Facebook ads")

    def test_a_service_without_a_title_is_named_after_its_kind(self):
        self.post("service_add", {"company": self.company.pk, "kind": "google_ads", "title": "", "is_active": "on"})
        self.assertEqual(Service.objects.get().title, "Google Ads")

    def test_edit_a_service(self):
        service = Service.objects.create(company=self.company, kind="seo", title="SEO")
        response = self.post("service_edit", {"company": self.company.pk, "kind": "seo", "title": "Search engine work"}, service_id=service.pk)
        self.assertRedirects(response, url("company", company_id=self.company.pk))
        service.refresh_from_db()
        self.assertEqual((service.title, service.is_active), ("Search engine work", False))


class DataSourceTests(Screens):
    def test_an_empty_list_says_what_to_do(self):
        response = self.get("sources")
        self.assertContains(response, "No data sources yet")
        self.assertContains(response, url("source_add"))

    def test_add_a_data_source(self):
        response = self.post("source_add", {"platform": "google", "label": "SSG Google Ads", "account_id": "111-222-3333",
                                            "method": "upload", "currency": "bdt"})
        self.assertRedirects(response, url("sources"))
        source = DataSource.objects.get()
        self.assertEqual((source.platform, source.label, source.account_id, source.method, source.currency),
                         ("google", "SSG Google Ads", "111-222-3333", "upload", "BDT"))
        self.assertContains(self.get("sources"), "SSG Google Ads")

    def test_the_way_data_arrives_must_fit_the_platform(self):
        response = self.post("source_add", {"platform": "meta", "label": "Meta", "account_id": "act_1", "method": "script", "currency": "BDT"})
        self.assertContains(response, "The Google Ads script only works for Google Ads")
        response = self.post("source_add", {"platform": "google", "label": "Google", "account_id": "1", "method": "api", "currency": "BDT"})
        self.assertContains(response, "The Meta Marketing API only works for Meta Ads")
        self.assertFalse(DataSource.objects.exists())

    def test_a_currency_is_three_letters(self):
        response = self.post("source_add", {"platform": "google", "label": "Google", "account_id": "1", "method": "upload", "currency": "taka"})
        self.assertContains(response, "three-letter")
        self.assertFalse(DataSource.objects.exists())

    def test_edit_a_data_source_and_never_show_its_secrets(self):
        source = factories.source(label="Old name")
        DataSource.objects.filter(pk=source.pk).update(token_hash="a" * 64, secret_encrypted="gAAAA-secret")
        page = self.get("source_edit", source_id=source.pk)
        self.assertNotContains(page, "a" * 64)
        self.assertNotContains(page, "gAAAA-secret")
        self.assertNotContains(self.get("sources"), "gAAAA-secret")
        response = self.post("source_edit", {"platform": "google", "label": "New name", "account_id": "111-222-3333",
                                             "method": "upload", "currency": "USD"}, source_id=source.pk)
        self.assertRedirects(response, url("sources"))
        source.refresh_from_db()
        self.assertEqual((source.label, source.currency, source.token_hash, source.secret_encrypted), ("New name", "USD", "a" * 64, "gAAAA-secret"))


class DashboardTests(Screens):
    def test_an_empty_back_office_says_where_to_start(self):
        response = self.get("home")
        self.assertContains(response, "Start by adding a company")
        self.assertContains(response, url("company_add"))

    def test_counts(self):
        service = factories.service("Super Star Group")
        factories.service("Other Company")
        source = factories.source()
        factories.campaign(source, "SSG Search", service=service)
        factories.campaign(source, "Nobody's campaign")
        factories.report(service, ["campaign"])
        ClientUser.objects.create(company=service.company, email="rahim@ssg.example")
        response = self.get("home")
        self.assertEqual(response.context["counts"], {"companies": 2, "services": 2, "campaigns": 2, "unassigned": 1, "reports": 1, "users": 1})

    def test_unassigned_campaigns_are_listed_with_a_way_to_assign_them(self):
        source = factories.source()
        factories.campaign(source, "Nobody's campaign")
        factories.campaign(source, "SSG Search", service=factories.service())
        response = self.get("home")
        self.assertContains(response, "Unassigned campaigns")
        self.assertContains(response, "Nobody&#x27;s campaign")
        self.assertContains(response, f"{url('campaigns')}?status=unassigned")
        waiting = [campaign.name for campaign in response.context["unassigned"]]
        self.assertEqual(waiting, ["Nobody's campaign"])

    def test_sources_show_their_last_update_and_error_and_old_ones_are_flagged(self):
        now = timezone.now()
        fresh = factories.source(label="Fresh source", account_id="1")
        old = factories.source(label="Old source", account_id="2")
        broken = factories.source(label="Broken source", account_id="3")
        factories.source(label="Empty source", account_id="4")
        DataSource.objects.filter(pk=fresh.pk).update(last_sync_at=now - timedelta(hours=3))
        DataSource.objects.filter(pk=old.pk).update(last_sync_at=now - timedelta(days=3, hours=1))
        DataSource.objects.filter(pk=broken.pk).update(last_sync_at=now - timedelta(hours=1), last_error="Meta said: token expired")

        response = self.get("home")
        states = {source.label: source.state for source in response.context["sources"]}
        self.assertEqual(states, {"Fresh source": "ok", "Old source": "stale", "Broken source": "error", "Empty source": "empty"})
        self.assertContains(response, "Not updated for 3 days")
        self.assertContains(response, "Meta said: token expired")
        self.assertContains(response, "No data yet")

    def test_an_imported_upload_counts_as_an_update(self):
        source = factories.source(label="CSV source")
        upload = Upload.objects.create(source=source, rows_imported=5)
        Upload.objects.filter(pk=upload.pk).update(created_at=timezone.now() - timedelta(hours=2))
        Upload.objects.create(source=factories.source(label="Never imported", account_id="9"), rows_imported=0)
        states = {source.label: source.state for source in self.get("home").context["sources"]}
        self.assertEqual(states, {"CSV source": "ok", "Never imported": "empty"})


class CampaignListTests(Screens):
    def setUp(self):
        super().setUp()
        self.service = factories.service("Super Star Group", title="Search ads")
        self.google = factories.source(label="SSG Google", account_id="1")
        self.meta = factories.source(platform=DataSource.META, label="SSG Meta", account_id="act_2")
        self.assigned = factories.campaign(self.google, "SSG Fan Sale", service=self.service)
        self.waiting = factories.campaign(self.google, "Winter Offer")
        self.reels = factories.campaign(self.meta, "ssg reels")

    def names(self, **filters):
        return [campaign.name for campaign in self.get("campaigns", filters).context["page"]]

    def test_with_no_campaigns_the_page_says_how_they_arrive(self):
        Campaign.objects.all().delete()
        response = self.get("campaigns")
        self.assertContains(response, "No campaigns yet")
        self.assertContains(response, url("upload_add"))

    def test_the_list_shows_where_each_campaign_is(self):
        response = self.get("campaigns")
        self.assertEqual(self.names(), ["SSG Fan Sale", "ssg reels", "Winter Offer"])
        self.assertContains(response, "Super Star Group: Search ads")
        self.assertContains(response, "Unassigned")
        self.assertContains(response, url("assignments"))

    def test_filters(self):
        self.assertEqual(self.names(status="unassigned"), ["ssg reels", "Winter Offer"])
        self.assertEqual(self.names(status="assigned"), ["SSG Fan Sale"])
        self.assertEqual(self.names(source=self.meta.pk), ["ssg reels"])
        self.assertEqual(self.names(service=self.service.pk), ["SSG Fan Sale"])
        self.assertEqual(self.names(q="SSG"), ["SSG Fan Sale", "ssg reels"])
        self.assertEqual(self.names(q="ssg", status="unassigned", source=self.meta.pk), ["ssg reels"])
        self.assertEqual(self.names(status="nonsense", source="abc"), ["SSG Fan Sale", "ssg reels", "Winter Offer"])

    def test_a_search_that_finds_nothing_says_so(self):
        response = self.get("campaigns", {"q": "zzz"})
        self.assertContains(response, "No campaigns match")

    def test_assigning_ticked_campaigns_first_shows_what_will_change(self):
        response = self.post("campaigns_assign", {"service": self.service.pk, "campaigns": [self.waiting.pk, self.reels.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([(campaign.name, before, after) for campaign, before, after in response.context["moves"]],
                         [("ssg reels", None, self.service), ("Winter Offer", None, self.service)])
        self.assertContains(response, "Winter Offer")
        self.assertContains(response, 'name="confirm"')
        self.assertFalse(MatchRule.objects.exists())
        self.assertIsNone(Campaign.objects.get(pk=self.waiting.pk).service)

    def test_confirming_makes_a_by_hand_assignment(self):
        response = self.post("campaigns_assign", {"service": self.service.pk, "campaigns": [self.waiting.pk, self.reels.pk],
                                                  "confirm": "1", "filters": "status=unassigned&next=https://evil.example"})
        self.assertRedirects(response, f"{url('campaigns')}?status=unassigned")
        rule = MatchRule.objects.get()
        self.assertEqual((rule.method, rule.service, rule.is_active), (MatchRule.MANUAL, self.service, True))
        self.assertEqual(set(rule.campaigns.all()), {self.waiting, self.reels})
        for campaign in Campaign.objects.filter(pk__in=[self.waiting.pk, self.reels.pk]):
            self.assertEqual((campaign.service, campaign.assigned_by), (self.service, Campaign.MANUAL))

    def test_moving_a_campaign_from_another_company_is_shown_as_a_move(self):
        other = factories.service("Other Company", title="Other ads")
        response = self.post("campaigns_assign", {"service": other.pk, "campaigns": [self.assigned.pk]})
        self.assertEqual([(campaign, before, after) for campaign, before, after in response.context["moves"]],
                         [(self.assigned, self.service, other)])
        self.assertContains(response, "Super Star Group: Search ads")
        self.assertContains(response, "Other Company: Other ads")

    def test_nothing_ticked_or_no_service_changes_nothing(self):
        response = self.client.post(url("campaigns_assign"), {"service": self.service.pk}, follow=True)
        self.assertContains(response, "Tick at least one campaign.")
        response = self.client.post(url("campaigns_assign"), {"campaigns": [self.waiting.pk], "confirm": "1"}, follow=True)
        self.assertContains(response, "Choose the company and service")
        self.assertFalse(MatchRule.objects.exists())

    def test_assigning_needs_a_post(self):
        self.assertEqual(self.get("campaigns_assign").status_code, 405)


class AssignmentTests(Screens):
    def setUp(self):
        super().setUp()
        self.service = factories.service("Super Star Group", title="Search ads")
        self.other = factories.service("Other Company", title="Other ads")
        self.source = factories.source(label="Shared Google account", account_id="1")
        self.fan = factories.campaign(self.source, "SSG Fan Sale")
        self.winter = factories.campaign(self.source, "Winter Offer")

    def name_rule(self, **changes):
        data = {"service": self.service.pk, "method": "name", "platform": "any", "field": "campaign", "comparison": "contains",
                "text": "ssg", "is_active": "on"}
        return data | changes

    def test_an_empty_list_says_what_to_do(self):
        response = self.get("assignments")
        self.assertContains(response, "No assignments yet")
        self.assertContains(response, url("assignment_add"))

    def test_the_method_is_a_dropdown_with_the_three_ways(self):
        response = self.get("assignment_add")
        self.assertContains(response, '<option value="account" selected>By ad account</option>', html=True)
        self.assertContains(response, '<option value="name">By naming rule</option>', html=True)
        self.assertContains(response, '<option value="manual">By hand</option>', html=True)
        self.assertContains(response, 'hx-target="#method-fields"')

    def test_only_the_fields_of_the_chosen_method_are_shown(self):
        fields = {"account": 'name="source"', "name": 'name="text"', "manual": 'name="campaigns"'}
        for method, own in fields.items():
            response = self.get("assignment_add", {"method": method})
            self.assertContains(response, own)
            for other_method, theirs in fields.items():
                if other_method != method:
                    self.assertNotContains(response, theirs)
        self.assertContains(self.get("assignment_add"), 'name="source"')  # nothing chosen yet: by ad account
        self.assertContains(self.get("assignment_add", {"method": "name"}), 'name="comparison"')

    def test_nothing_can_be_saved_before_its_preview_was_shown(self):
        page = self.get("assignment_add")
        self.assertNotContains(page, 'name="save"')
        response = self.post("assignment_add", self.name_rule(save="1"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MatchRule.objects.exists())
        self.assertContains(response, 'name="save"')

    def test_the_preview_lists_the_campaigns_that_would_move_and_saves_nothing(self):
        response = self.post("assignment_add", self.name_rule())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["moves"], [(self.fan, None, self.service)])
        self.assertContains(response, "SSG Fan Sale")
        self.assertContains(response, "1 campaign will change")
        preview = response.content.decode()
        self.assertNotIn("Winter Offer", preview[preview.index('id="preview"'):])
        self.assertFalse(MatchRule.objects.exists())
        self.assertIsNone(Campaign.objects.get(pk=self.fan.pk).service)

    def test_saving_after_the_preview_assigns_the_campaigns(self):
        previewed = self.post("assignment_add", self.name_rule()).context["previewed"]
        response = self.post("assignment_add", self.name_rule(save="1", previewed=previewed))
        self.assertRedirects(response, url("assignments"))
        rule = MatchRule.objects.get()
        self.assertEqual((rule.method, rule.field, rule.comparison, rule.text, rule.source), ("name", "campaign", "contains", "ssg", None))
        self.assertEqual(Campaign.objects.get(pk=self.fan.pk).service, self.service)
        self.assertIsNone(Campaign.objects.get(pk=self.winter.pk).service)
        self.assertContains(self.get("assignments"), "Campaign name contains “ssg”")

    def test_a_form_changed_after_its_preview_is_previewed_again_not_saved(self):
        previewed = self.post("assignment_add", self.name_rule()).context["previewed"]
        response = self.post("assignment_add", self.name_rule(text="winter", save="1", previewed=previewed))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MatchRule.objects.exists())
        self.assertEqual(response.context["moves"], [(self.winter, None, self.service)])

    def test_the_preview_shows_a_campaign_leaving_another_company(self):
        MatchRule.objects.create(service=self.other, method=MatchRule.ACCOUNT, source=self.source)
        from core.matching import apply_rules

        apply_rules()
        response = self.post("assignment_add", self.name_rule())
        self.assertEqual(response.context["moves"], [(self.fan, self.other, self.service)])
        self.assertContains(response, "Other Company: Other ads")

    def test_a_preview_with_nothing_to_move_says_so_and_can_still_be_saved(self):
        response = self.post("assignment_add", self.name_rule(text="no such campaign"))
        self.assertEqual(response.context["moves"], [])
        self.assertContains(response, "No campaign changes")
        self.assertContains(response, 'name="save"')

    def test_by_ad_account(self):
        data = {"service": self.service.pk, "method": "account", "source": self.source.pk, "is_active": "on"}
        response = self.post("assignment_add", data)
        self.assertEqual(response.context["moves"], [(self.fan, None, self.service), (self.winter, None, self.service)])
        self.post("assignment_add", data | {"save": "1", "previewed": response.context["previewed"]})
        rule = MatchRule.objects.get()
        self.assertEqual((rule.method, rule.source, rule.text), ("account", self.source, ""))
        self.assertEqual(Campaign.objects.filter(service=self.service, assigned_by="account").count(), 2)

    def test_by_hand(self):
        data = {"service": self.service.pk, "method": "manual", "campaigns": [self.winter.pk], "is_active": "on"}
        response = self.post("assignment_add", data)
        self.assertEqual(response.context["moves"], [(self.winter, None, self.service)])
        self.post("assignment_add", data | {"save": "1", "previewed": response.context["previewed"]})
        self.assertEqual(list(MatchRule.objects.get().campaigns.all()), [self.winter])
        self.assertEqual(Campaign.objects.get(pk=self.winter.pk).assigned_by, "manual")

    def test_each_method_needs_its_own_field(self):
        cases = [
            (self.name_rule(text="  "), "Type the text to look for."),
            ({"service": self.service.pk, "method": "account", "is_active": "on"}, "Choose the ad account."),
            ({"service": self.service.pk, "method": "manual", "is_active": "on"}, "Tick at least one campaign."),
        ]
        for data, message in cases:
            response = self.post("assignment_add", data | {"save": "1"})
            self.assertContains(response, message)
            self.assertIsNone(response.context["moves"])
            self.assertNotContains(response, 'name="save"')
        self.assertFalse(MatchRule.objects.exists())

    def test_fields_of_another_method_are_not_kept(self):
        data = {"service": self.service.pk, "method": "account", "source": self.source.pk, "text": "ssg", "comparison": "starts_with",
                "campaigns": [self.fan.pk], "is_active": "on"}
        previewed = self.post("assignment_add", data).context["previewed"]
        self.post("assignment_add", data | {"save": "1", "previewed": previewed})
        rule = MatchRule.objects.get()
        self.assertEqual((rule.text, rule.comparison, rule.campaigns.count()), ("", "contains", 0))

    def saved_name_rule(self):
        from core.matching import apply_rules

        rule = MatchRule.objects.create(service=self.service, method=MatchRule.NAME, text="ssg")
        apply_rules()
        return rule

    def test_the_edit_page_shows_the_assignment_as_it_is(self):
        rule = self.saved_name_rule()
        response = self.get("assignment_edit", rule_id=rule.pk)
        self.assertContains(response, '<option value="name" selected>By naming rule</option>', html=True)
        self.assertContains(response, 'value="ssg"')
        self.assertNotContains(response, 'name="source"')

    def test_switching_an_assignment_off_shows_and_then_does_the_unassigning(self):
        rule = self.saved_name_rule()
        data = self.name_rule()
        del data["is_active"]
        response = self.post("assignment_edit", data, rule_id=rule.pk)
        self.assertEqual(response.context["moves"], [(self.fan, self.service, None)])
        self.assertContains(response, "Unassigned")
        self.assertEqual(Campaign.objects.get(pk=self.fan.pk).service, self.service)

        response = self.post("assignment_edit", data | {"save": "1", "previewed": response.context["previewed"]}, rule_id=rule.pk)
        self.assertRedirects(response, url("assignments"))
        self.assertFalse(MatchRule.objects.get().is_active)
        self.assertEqual(MatchRule.objects.count(), 1)
        self.assertIsNone(Campaign.objects.get(pk=self.fan.pk).service)

    def test_changing_the_method_of_an_assignment_drops_the_old_fields(self):
        rule = self.saved_name_rule()
        data = {"service": self.service.pk, "method": "account", "source": self.source.pk, "is_active": "on"}
        previewed = self.post("assignment_edit", data, rule_id=rule.pk).context["previewed"]
        self.post("assignment_edit", data | {"save": "1", "previewed": previewed}, rule_id=rule.pk)
        rule.refresh_from_db()
        self.assertEqual((rule.method, rule.text, rule.source), ("account", "", self.source))
        self.assertEqual(Campaign.objects.filter(service=self.service).count(), 2)

    def test_removing_an_assignment_asks_first_and_says_what_will_change(self):
        rule = self.saved_name_rule()
        response = self.get("assignment_delete", rule_id=rule.pk)
        self.assertEqual(response.context["moves"], [(self.fan, self.service, None)])
        self.assertContains(response, "SSG Fan Sale")
        self.assertTrue(MatchRule.objects.filter(pk=rule.pk, is_active=True).exists())
        self.assertEqual(Campaign.objects.get(pk=self.fan.pk).service, self.service)

        response = self.post("assignment_delete", rule_id=rule.pk)
        self.assertRedirects(response, url("assignments"))
        self.assertFalse(MatchRule.objects.exists())
        self.assertIsNone(Campaign.objects.get(pk=self.fan.pk).service)

    def test_the_list_shows_each_assignment(self):
        self.saved_name_rule()
        MatchRule.objects.create(service=self.other, method=MatchRule.ACCOUNT, source=self.source, is_active=False)
        by_hand = MatchRule.objects.create(service=self.other, method=MatchRule.MANUAL)
        by_hand.campaigns.set([self.fan, self.winter])
        response = self.get("assignments")
        for text in ("Campaign name contains “ssg”", "Everything in Shared Google account", "2 campaigns picked by hand",
                     "By naming rule", "By ad account", "By hand", "Switched off", "Super Star Group: Search ads"):
            self.assertContains(response, text)


class ReportTests(Screens):
    def setUp(self):
        super().setUp()
        self.service = factories.service("Super Star Group", title="Search ads")

    def report(self, **changes):
        data = {"service": self.service.pk, "title": "Monthly numbers", "slug": "", "level": "campaign",
                "columns": ["clicks", "campaign", "impressions"], "default_days": "30", "is_shared": "on"}
        return data | changes

    def test_an_empty_list_says_what_to_do(self):
        response = self.get("reports")
        self.assertContains(response, "No reports yet")
        self.assertContains(response, url("report_add"))

    def test_the_tick_boxes_are_the_columns_of_the_level(self):
        def ticks(**query):
            return [key for key, _ in self.get("report_add", query).context["form"].fields["columns"].choices]

        self.assertEqual(ticks(), ["day", "campaign", "impressions", "clicks", "ctr", "cost", "cpc", "conversions"])
        self.assertIn("ad", ticks(level="ad"))
        self.assertIn("final_url", ticks(level="ad"))
        self.assertNotIn("ad", ticks(level="ad_group"))
        self.assertEqual(ticks(level="placement"), ["day", "campaign", "placement", "impressions", "clicks", "ctr", "cost", "cpc"])
        page = self.get("report_add", {"level": "ad", "columns": ["clicks", "ad"]})
        self.assertContains(page, 'value="final_url"')
        self.assertContains(page, 'hx-target="#level-columns"')
        self.assertEqual(page.context["form"]["columns"].value(), ["clicks", "ad"])

    def test_nothing_is_ticked_on_a_new_report(self):
        self.assertNotContains(self.get("report_add"), "checked")

    def test_add_a_report(self):
        response = self.post("report_add", self.report())
        self.assertRedirects(response, url("reports"))
        report = Report.objects.get()
        self.assertEqual((report.service, report.title, report.level, report.default_days, report.is_shared),
                         (self.service, "Monthly numbers", "campaign", 30, True))
        self.assertEqual(report.columns, ["campaign", "impressions", "clicks"])  # the catalogue's order, whatever order they came in
        self.assertEqual(report.slug, "super-star-group-monthly-numbers")

    def test_a_report_is_a_draft_unless_shared_is_ticked(self):
        data = self.report()
        del data["is_shared"]
        self.post("report_add", data)
        self.assertFalse(Report.objects.get().is_shared)

    def test_a_column_of_another_level_or_an_unknown_one_is_refused(self):
        for columns in (["campaign", "ad"], ["campaign", "password"], ["placement"]):
            response = self.post("report_add", self.report(columns=columns))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context["form"].errors["columns"])
        self.assertFalse(Report.objects.exists())

    def test_a_report_needs_a_column(self):
        response = self.post("report_add", self.report(columns=[]))
        self.assertContains(response, "Tick at least one column.")
        self.assertFalse(Report.objects.exists())

    def test_two_reports_cannot_share_a_link_name(self):
        factories.report(self.service, ["campaign"], slug="ssg")
        response = self.post("report_add", self.report(slug="ssg"))
        self.assertContains(response, "Another report already has this link name.")
        self.post("report_add", self.report())
        self.post("report_add", self.report())
        self.assertEqual(sorted(Report.objects.values_list("slug", flat=True)),
                         ["ssg", "super-star-group-monthly-numbers", "super-star-group-monthly-numbers-2"])

    def test_edit_a_report(self):
        report = factories.report(self.service, ["campaign", "clicks", "cost"], slug="ssg")
        page = self.get("report_edit", report_id=report.pk)
        self.assertEqual(page.context["form"]["columns"].value(), ["campaign", "clicks", "cost"])
        response = self.post("report_edit", {"service": self.service.pk, "title": "Clicks only", "slug": "ssg", "level": "campaign",
                                             "columns": ["campaign", "clicks"], "default_days": "7"}, report_id=report.pk)
        self.assertRedirects(response, url("reports"))
        report.refresh_from_db()
        self.assertEqual((report.title, report.slug, report.columns, report.default_days, report.is_shared),
                         ("Clicks only", "ssg", ["campaign", "clicks"], 7, False))

    def test_the_reports_own_link_is_shown_for_copying(self):
        report = factories.report(self.service, ["campaign"], slug="ssg-campaigns")
        link = "http://analytics.marketian.net/reports/ssg-campaigns/"
        self.assertContains(self.get("reports"), link)
        self.assertContains(self.get("report_edit", report_id=report.pk), link)
        self.assertContains(self.get("reports"), url("report_view", report_id=report.pk))
        self.assertContains(self.get("reports"), "View as client")

    def test_view_as_client_shows_only_the_ticked_columns(self):
        source = factories.source()
        mine = factories.campaign(source, "SSG Fan Sale", service=self.service)
        theirs = factories.campaign(source, "Other campaign", service=factories.service("Other Company"))
        today = timezone.localdate()
        factories.row(mine, day=today, impressions=4321, clicks=6417, cost="1234.50")
        factories.row(theirs, day=today, impressions=97531, clicks=8642, cost="5555")
        report = factories.report(self.service, ["campaign", "clicks"], slug="ssg", shared=False)

        response = self.get("report_view", report_id=report.pk)
        self.assertEqual([column["label"] for column in response.context["columns"]], ["Campaign", "Clicks"])
        self.assertContains(response, "SSG Fan Sale")
        self.assertContains(response, "6,417")
        for hidden in ("4,321", "4321", "1,234.50", "1234.5", "Impressions", "Cost", "Other campaign", "97,531", "8,642", "5,555"):
            self.assertNotContains(response, hidden)
        self.assertContains(response, "not shared yet")

    def test_view_as_client_shows_money_with_its_currency_and_follows_the_date_buttons(self):
        source = factories.source()
        mine = factories.campaign(source, "SSG Fan Sale", service=self.service)
        today = timezone.localdate()
        factories.row(mine, day=today, impressions=1000, clicks=50, cost="1234.50")
        factories.row(mine, day=today - timedelta(days=20), impressions=3000, clicks=10, cost="100")
        report = factories.report(self.service, ["campaign", "impressions", "clicks", "ctr", "cost"], slug="ssg")

        response = self.get("report_view", {"range": "7"}, report_id=report.pk)
        self.assertEqual([column["label"] for column in response.context["columns"]], ["Campaign", "Impressions", "Clicks", "CTR", "Cost (BDT)"])
        self.assertContains(response, "1,234.50")
        self.assertContains(response, "5.00%")
        self.assertContains(self.get("report_view", report_id=report.pk), "1,334.50")  # the report's own 30 days

    def test_view_as_client_with_no_numbers_says_so(self):
        report = factories.report(self.service, ["campaign", "clicks"], slug="ssg")
        self.assertContains(self.get("report_view", report_id=report.pk), "No numbers for these days")


class ClientUserTests(Screens):
    PASSWORD = "tiger-lamp-42"

    def setUp(self):
        super().setUp()
        self.service = factories.service("Super Star Group", title="Search ads")
        self.company = self.service.company
        self.report = factories.report(self.service, ["campaign"], slug="ssg-campaigns")
        self.draft = factories.report(self.service, ["campaign"], slug="ssg-draft", shared=False)
        self.foreign = factories.report(factories.service("Other Company"), ["campaign"], slug="other-campaigns")

    def person(self, **changes):
        data = {"name": "Rahim Uddin", "email": "Rahim@SSG.example", "company": self.company.pk,
                "password1": self.PASSWORD, "password2": self.PASSWORD, "access": "all"}
        return data | changes

    def existing(self, **fields):
        user = ClientUser(company=self.company, email="rahim@ssg.example", name="Rahim Uddin", **fields)
        user.set_password(self.PASSWORD)
        user.save()
        return user

    def test_an_empty_list_says_what_to_do(self):
        response = self.get("client_users")
        self.assertContains(response, "No client users yet")
        self.assertContains(response, url("client_user_add"))

    def test_add_a_client_user(self):
        response = self.client.post(url("client_user_add"), self.person(), follow=True)
        self.assertRedirects(response, url("client_users"))
        user = ClientUser.objects.get()
        self.assertEqual((user.name, user.email, user.company, user.is_active), ("Rahim Uddin", "rahim@ssg.example", self.company, True))
        self.assertTrue(user.check_password(self.PASSWORD))
        self.assertTrue(user.must_change_password)
        self.assertNotEqual(user.password, self.PASSWORD)
        self.assertFalse(ReportAccess.objects.exists())
        self.assertContains(response, "rahim@ssg.example")
        self.assertContains(response, "Every shared report")
        self.assertNotContains(response, self.PASSWORD)
        self.assertNotContains(response, user.password)

    def test_the_add_page_lists_only_the_reports_of_the_chosen_company(self):
        self.assertNotContains(self.get("client_user_add"), "ssg-campaigns")
        response = self.get("client_user_add", {"company": self.company.pk})
        self.assertContains(response, "ssg-campaigns")
        self.assertContains(response, "ssg-draft (Search ads) · not shared yet")
        self.assertNotContains(response, "other-campaigns")
        self.assertContains(response, 'hx-target="#company-reports"')

    def test_add_a_client_user_who_may_open_chosen_reports_only(self):
        self.post("client_user_add", self.person(access="chosen", reports=[self.report.pk]))
        user = ClientUser.objects.get()
        self.assertEqual([access.report for access in user.report_access.all()], [self.report])
        self.assertContains(self.get("client_users"), "1 chosen report")

    def test_chosen_reports_with_none_ticked_is_refused(self):
        # No rows would mean "every shared report": the opposite of what was asked for.
        response = self.post("client_user_add", self.person(access="chosen"))
        self.assertContains(response, "Tick at least one report")
        self.assertFalse(ClientUser.objects.exists())

    def test_a_report_of_another_company_cannot_be_given(self):
        response = self.post("client_user_add", self.person(access="chosen", reports=[self.report.pk, self.foreign.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors["reports"])
        self.assertFalse(ClientUser.objects.exists())
        self.assertFalse(ReportAccess.objects.exists())

    def test_ticks_are_ignored_when_every_shared_report_is_chosen(self):
        self.post("client_user_add", self.person(access="all", reports=[self.report.pk]))
        self.assertTrue(ClientUser.objects.exists())
        self.assertFalse(ReportAccess.objects.exists())

    def test_password_slips_are_caught_and_the_password_is_not_sent_back(self):
        cases = [
            (self.person(password2="tiger-lamp-43"), "The two passwords are not the same."),
            (self.person(password1="short", password2="short"), "at least 8 characters"),
            (self.person(password1="", password2=""), "This field is required"),
        ]
        for data, message in cases:
            response = self.post("client_user_add", data)
            self.assertContains(response, message)
            self.assertNotContains(response, "tiger-lamp")
            self.assertNotContains(response, 'value="short"')
        self.assertFalse(ClientUser.objects.exists())

    def test_an_email_is_used_once_whatever_the_capitals(self):
        self.existing()
        response = self.post("client_user_add", self.person(email="RAHIM@ssg.example"))
        self.assertContains(response, "Another client user already has this email.")
        self.assertEqual(ClientUser.objects.count(), 1)

    def test_edit_a_client_user_without_touching_the_password(self):
        user = self.existing(must_change_password=False)
        page = self.get("client_user_edit", user_id=user.pk)
        self.assertNotContains(page, 'type="password"')
        self.assertNotContains(page, user.password)
        response = self.post("client_user_edit", {"name": "Rahim U.", "email": "rahim@ssg.example", "company": self.company.pk,
                                                  "access": "chosen", "reports": [self.draft.pk]}, user_id=user.pk)
        self.assertRedirects(response, url("client_users"))
        user.refresh_from_db()
        self.assertEqual(user.name, "Rahim U.")
        self.assertTrue(user.check_password(self.PASSWORD))
        self.assertFalse(user.must_change_password)
        self.assertEqual([access.report for access in user.report_access.all()], [self.draft])

        page = self.get("client_user_edit", user_id=user.pk)
        self.assertEqual(page.context["form"]["access"].value(), "chosen")
        self.assertEqual(list(page.context["form"]["reports"].value()), [self.draft.pk])

        self.post("client_user_edit", {"name": "Rahim U.", "email": "rahim@ssg.example", "company": self.company.pk, "access": "all"}, user_id=user.pk)
        self.assertFalse(user.report_access.exists())

    def test_moving_a_user_to_another_company_cannot_keep_the_old_companys_reports(self):
        user = self.existing()
        ReportAccess.objects.create(user=user, report=self.report)
        data = {"name": "Rahim", "email": "rahim@ssg.example", "company": self.foreign.service.company.pk, "access": "chosen", "reports": [self.report.pk]}
        response = self.post("client_user_edit", data, user_id=user.pk)
        self.assertTrue(response.context["form"].errors["reports"])
        user.refresh_from_db()
        self.assertEqual(user.company, self.company)

        self.post("client_user_edit", data | {"reports": [self.foreign.pk]}, user_id=user.pk)
        user.refresh_from_db()
        self.assertEqual(user.company, self.foreign.service.company)
        self.assertEqual([access.report for access in user.report_access.all()], [self.foreign])

    def test_reset_a_password(self):
        user = self.existing(must_change_password=False)
        page = self.get("client_user_password", user_id=user.pk)
        self.assertEqual(page.content.decode().count('type="password"'), 2)
        response = self.client.post(url("client_user_password", user_id=user.pk),
                                    {"password1": "new-river-stone-9", "password2": "new-river-stone-9"}, follow=True)
        self.assertRedirects(response, url("client_users"))
        user.refresh_from_db()
        self.assertTrue(user.check_password("new-river-stone-9"))
        self.assertFalse(user.check_password(self.PASSWORD))
        self.assertTrue(user.must_change_password)
        self.assertNotContains(response, "new-river-stone-9")
        self.assertNotContains(response, user.password)
        self.assertContains(response, "choose their own at the next sign-in")

    def test_a_reset_with_two_different_passwords_changes_nothing(self):
        user = self.existing(must_change_password=False)
        response = self.post("client_user_password", {"password1": "new-river-stone-9", "password2": "new-river-stone-8"}, user_id=user.pk)
        self.assertContains(response, "The two passwords are not the same.")
        self.assertNotContains(response, "new-river-stone")
        user.refresh_from_db()
        self.assertTrue(user.check_password(self.PASSWORD))
        self.assertFalse(user.must_change_password)

    def test_switching_a_login_off_asks_first(self):
        user = self.existing()
        response = self.get("client_user_deactivate", user_id=user.pk)
        self.assertContains(response, "rahim@ssg.example")
        self.assertTrue(ClientUser.objects.get().is_active)

        response = self.post("client_user_deactivate", user_id=user.pk)
        self.assertRedirects(response, url("client_users"))
        self.assertFalse(ClientUser.objects.get().is_active)
        self.assertContains(self.get("client_users"), "Switched off")

    def test_switching_a_login_back_on_needs_a_post(self):
        user = self.existing(is_active=False)
        self.assertEqual(self.get("client_user_activate", user_id=user.pk).status_code, 405)
        self.assertFalse(ClientUser.objects.get().is_active)
        self.assertRedirects(self.post("client_user_activate", user_id=user.pk), url("client_users"))
        self.assertTrue(ClientUser.objects.get().is_active)


GOOGLE_CSV = (
    "Day,Campaign,Campaign ID,Impr.,Clicks,Cost,Currency code\n"
    '2026-11-20,SSG Fan Sale,1001,"1,200",30,450.50,BDT\n'
    "2026-11-21,SSG Fan Sale,1001,900,12,300.00,BDT\n"
    "2026-11-21,Winter Offer,1002,many,1,1.00,BDT\n"
)
NO_DAY_CSV = "Campaign,Campaign ID,Impr.,Clicks,Cost\nSSG Fan Sale,1001,100,3,45\n"


@uploads_kept_apart
class UploadTests(Screens):
    def setUp(self):
        super().setUp()
        self.source = factories.source(label="SSG Google CSV", account_id="111-222-3333")

    def send(self, text=GOOGLE_CSV, name="report.csv", source=None, follow=True):
        file = SimpleUploadedFile(name, text.encode("utf-8"), content_type="text/csv")
        return self.client.post(url("upload_add"), {"source": (source or self.source).pk, "file": file}, follow=follow)

    def test_an_empty_history_says_what_to_do(self):
        response = self.get("uploads")
        self.assertContains(response, "No files uploaded yet")
        self.assertContains(response, url("upload_add"))

    def test_without_a_csv_source_the_pages_say_to_add_one_first(self):
        DataSource.objects.all().delete()
        factories.source(method=DataSource.SCRIPT, label="Script source")
        for name in ("uploads", "upload_add"):
            response = self.get(name)
            self.assertContains(response, "Add a data source")
            self.assertContains(response, url("source_add"))

    def test_only_csv_sources_can_be_chosen(self):
        script = factories.source(method=DataSource.SCRIPT, label="Script source", account_id="9")
        page = self.get("upload_add")
        self.assertContains(page, "SSG Google CSV")
        self.assertNotContains(page, "Script source")
        response = self.send(source=script)
        self.assertTrue(response.context["form"].errors["source"])
        self.assertFalse(Upload.objects.exists())

    def test_the_form_sends_the_file_the_plain_way(self):
        self.assertContains(self.get("upload_add"), 'enctype="multipart/form-data" hx-boost="false"')

    def test_uploading_shows_a_preview_with_the_errors_and_imports_nothing(self):
        response = self.send()
        upload = Upload.objects.get()
        self.assertRedirects(response, url("upload", upload_id=upload.pk))
        self.assertEqual((upload.source, upload.uploaded_by, upload.rows_imported), (self.source, self.staff, 0))
        self.assertEqual((str(upload.day_from), str(upload.day_to)), ("2026-11-20", "2026-11-21"))
        self.assertEqual(len(upload.errors), 1)
        self.assertTrue(upload.file.name.endswith(".csv"))

        self.assertContains(response, "Row 4")
        self.assertContains(response, "“many” in the Impr. column is not a number")
        self.assertContains(response, "SSG Fan Sale")
        self.assertContains(response, "20 Nov 2026")
        self.assertContains(response, "1,200")
        self.assertEqual((response.context["row_count"], response.context["campaign_count"]), (2, 1))
        self.assertContains(response, url("upload_import", upload_id=upload.pk))
        self.assertFalse(MetricRow.objects.exists())
        self.assertFalse(Campaign.objects.exists())

    def test_importing_stores_the_rows_and_runs_the_assignments(self):
        service = factories.service("Super Star Group")
        MatchRule.objects.create(service=service, method=MatchRule.NAME, text="ssg")
        self.send()
        upload = Upload.objects.get()
        response = self.client.post(url("upload_import", upload_id=upload.pk), follow=True)
        self.assertRedirects(response, url("uploads"))
        self.assertContains(response, "Imported 2 rows into SSG Google CSV")
        self.assertContains(response, "1 row with problems was left out")
        self.assertEqual(MetricRow.objects.count(), 2)
        self.assertEqual(sum(row.impressions for row in MetricRow.objects.all()), 2100)
        self.assertEqual(Campaign.objects.get().service, service)
        upload.refresh_from_db()
        self.assertEqual(upload.rows_imported, 2)
        self.assertContains(response, "2 rows imported")

    def test_an_upload_is_imported_once_and_the_same_file_again_adds_nothing(self):
        self.send()
        first = Upload.objects.get()
        self.post("upload_import", upload_id=first.pk)
        response = self.client.post(url("upload_import", upload_id=first.pk), follow=True)
        self.assertContains(response, "already imported")

        self.send()
        second = Upload.objects.exclude(pk=first.pk).get()
        self.post("upload_import", upload_id=second.pk)
        self.assertEqual(MetricRow.objects.count(), 2)
        self.assertEqual(sum(row.impressions for row in MetricRow.objects.all()), 2100)

    def test_a_file_that_cannot_be_used_says_why_and_offers_no_import(self):
        response = self.send(NO_DAY_CSV)
        upload = Upload.objects.get()
        self.assertContains(response, "no day column")
        self.assertNotContains(response, url("upload_import", upload_id=upload.pk))
        response = self.client.post(url("upload_import", upload_id=upload.pk), follow=True)
        self.assertContains(response, "nothing in this file to import")
        self.assertFalse(MetricRow.objects.exists())
        self.assertContains(self.get("uploads"), "Not imported")

    def test_a_file_that_is_not_csv_is_refused(self):
        response = self.send(name="report.xlsx")
        self.assertContains(response, "That isn&#x27;t a CSV file")
        self.assertFalse(Upload.objects.exists())

    def test_days_an_automatic_source_already_has_are_only_replaced_when_asked(self):
        script = factories.source(method=DataSource.SCRIPT, label="SSG Google script", account_id="111-222-3333")
        factories.row(factories.campaign(script, "SSG Fan Sale", external_id="1001"), day=factories.DAY, impressions=5)
        self.send()
        upload = Upload.objects.get()

        response = self.post("upload_import", upload_id=upload.pk)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already gets its numbers automatically")
        self.assertContains(response, 'name="replace"')
        self.assertEqual(MetricRow.objects.count(), 1)
        self.assertEqual(Upload.objects.get().rows_imported, 0)
        self.assertNotContains(self.get("upload", upload_id=upload.pk), 'name="replace"')  # only offered after a refusal

        response = self.post("upload_import", {"replace": "on"}, upload_id=upload.pk)
        self.assertRedirects(response, url("uploads"))
        self.assertEqual(Upload.objects.get().rows_imported, 2)
        self.assertEqual(sum(row.impressions for row in MetricRow.objects.all()), 2100)

    def test_a_stored_file_that_went_missing_is_an_error_not_a_crash(self):
        upload = Upload.objects.create(source=self.source, file="uploads/2026/11/gone.csv")
        response = self.get("upload", upload_id=upload.pk)
        self.assertContains(response, "no longer on the server")
        self.assertEqual(self.get("upload", upload_id=Upload.objects.create(source=self.source).pk).status_code, 200)

    def test_importing_needs_a_post(self):
        self.send()
        self.assertEqual(self.get("upload_import", upload_id=Upload.objects.get().pk).status_code, 405)
        self.assertFalse(MetricRow.objects.exists())


@uploads_kept_apart
class WholeBackOfficeTests(Screens):
    def test_a_company_its_service_report_and_client_user_are_made_through_the_forms(self):
        self.post("company_add", {"name": "Super Star Group", "contact_name": "Rahim", "is_active": "on"})
        company = Company.objects.get()
        self.post("service_add", {"company": company.pk, "kind": "google_ads", "title": "Search ads", "is_active": "on"})
        service = Service.objects.get()
        self.post("report_add", {"service": service.pk, "title": "Campaigns", "slug": "", "level": "campaign",
                                 "columns": ["campaign", "impressions", "clicks"], "default_days": "30", "is_shared": "on"})
        report = Report.objects.get()
        self.post("client_user_add", {"name": "Rahim Uddin", "email": "rahim@ssg.example", "company": company.pk,
                                      "password1": "tiger-lamp-42", "password2": "tiger-lamp-42", "access": "chosen", "reports": [report.pk]})
        user = ClientUser.objects.get()

        self.assertEqual((service.company, report.service, user.company), (company, service, company))
        self.assertEqual(report.columns, ["campaign", "impressions", "clicks"])
        self.assertTrue(report.is_shared)
        self.assertTrue(user.check_password("tiger-lamp-42"))
        self.assertEqual([access.report for access in user.report_access.all()], [report])
        page = self.get("company", company_id=company.pk)
        for text in ("Search ads", "Campaigns", "rahim@ssg.example"):
            self.assertContains(page, text)

    def test_every_page_opens_for_staff(self):
        service = factories.service("Super Star Group")
        source = factories.source()
        campaign = factories.campaign(source, "SSG Fan Sale", service=service)
        factories.row(campaign, day=timezone.localdate(), impressions=10, clicks=1, cost="5")
        rule = MatchRule.objects.create(service=service, method=MatchRule.MANUAL)
        rule.campaigns.set([campaign])
        report = factories.report(service, ["campaign", "clicks", "cost"])
        user = ClientUser.objects.create(company=service.company, email="rahim@ssg.example", name="Rahim")
        ReportAccess.objects.create(user=user, report=report)
        upload = Upload.objects.create(source=source, uploaded_by=self.staff)
        upload.file.save("report.csv", ContentFile(GOOGLE_CSV.encode("utf-8")))
        live_link = LiveLink.objects.create(service=service, slug="eid-sale")
        ids = {"company_id": service.company.pk, "service_id": service.pk, "rule_id": rule.pk, "report_id": report.pk,
               "user_id": user.pk, "source_id": source.pk, "upload_id": upload.pk, "link_id": live_link.pk}
        post_only = {"campaigns_assign", "client_user_activate", "upload_import"}

        for name, keys in named_pages():
            response = self.get(name, **{key: ids[key] for key in keys})
            expected = 405 if name in post_only else 302 if name in OPEN_TO_ALL else 200
            self.assertEqual(response.status_code, expected, name)
