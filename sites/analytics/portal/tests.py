import csv
import io
from datetime import datetime, timedelta, timezone as tz
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import dateformat, timezone

from core.models import ClientUser, DataSource, MetricRow, Report, ReportAccess, Service
from core.tests import factories as make

User = get_user_model()

ADMIN = "admin.marketian.net"
PORTAL = "analytics.marketian.net"
two_hosts = override_settings(
    ADMIN_HOSTS=[ADMIN], PORTAL_HOSTS=[PORTAL], ALLOWED_HOSTS=[ADMIN, PORTAL, "localhost"],
    # A quick hasher (the tests sign in dozens of times) and a cache of their own for the login counter.
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)

PASSWORD = "river-stone-4821"
NEW_PASSWORD = "window-garden-7755"
# A cost no other number on a page looks like: if any spelling of it reaches the browser, a test sees it.
SECRET_COST = "98765.4321"
SECRET_COST_SPELLINGS = ("98765", "98,765", "98 765", "765.43")
WRONG = "That email and password don"
LOCKED = "Too many attempts. Try again in 15 minutes."


def client_user(company, email, name="", password=PASSWORD, **fields):
    fields.setdefault("must_change_password", False)
    user = ClientUser(company=company, email=email, name=name, **fields)
    user.set_password(password)
    user.save()
    return user


@two_hosts
class PortalHostTests(TestCase):
    """analytics.marketian.net: the client site. Signed out, only the login page answers."""

    def setUp(self):
        cache.clear()
        self.client = Client(headers={"host": PORTAL})

    def test_the_home_page_sends_signed_out_visitors_to_the_login_page(self):
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)

    def test_the_login_page_has_a_password_field_and_no_way_to_register(self):
        response = self.client.get("/login/")
        self.assertContains(response, 'type="password"')
        self.assertContains(response, "Marketian")
        self.assertContains(response, 'class="badge-panel">Analytics<')
        for text in ("Register", "register", "Sign up", "sign up", "signup", "Create account", "/accounts/"):
            self.assertNotContains(response, text)

    def test_wrong_details_get_one_plain_message(self):
        response = self.client.post("/login/", {"email": "nobody@example.com", "password": "wrong"})
        self.assertContains(response, WRONG)
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)

    def test_back_office_pages_do_not_exist_here(self):
        for path in ("/companies/", "/admin-signin/", "/admin/", "/accounts/login/", "/accounts/oidc/marketian/login/", "/signout/"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_there_is_no_page_to_make_an_account_or_reset_a_password_by_email(self):
        for path in ("/register/", "/signup/", "/sign-up/", "/password-reset/", "/password_reset/", "/reset/", "/forgot/"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_a_staff_session_means_nothing_here(self):
        self.client.force_login(User.objects.create_user("owner", "owner@marketian.net", is_staff=True))
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/profile/"), "/login/?next=/profile/", fetch_redirect_response=False)

    def test_health_check(self):
        self.assertEqual(self.client.get("/healthz").status_code, 200)


class PortalCase(TestCase):
    """Two companies, each with one service, one campaign, one report and one client login.
    Super Star Group's report hides the cost; Acme's shows it."""

    def setUp(self):
        cache.clear()
        self.client = Client(headers={"host": PORTAL})
        self.today = timezone.localdate()
        self.source = make.source()
        self.ssg = make.service("Super Star Group", title="Google Ads")
        self.acme = make.service("Acme Ltd", kind=Service.META_ADS, title="Meta Ads")
        self.fan = make.campaign(self.source, "SSG Fan Sale", service=self.ssg)
        make.row(self.fan, self.today, impressions=12345, clicks=678, cost=SECRET_COST, conversions="12")
        self.bulbs = make.campaign(self.source, "Acme Bulbs", service=self.acme)
        make.row(self.bulbs, self.today, impressions=55555, clicks=4444, cost="31337.77")
        self.ssg_report = make.report(self.ssg, ["campaign", "impressions", "clicks"], slug="ssg-campaigns")
        self.acme_report = make.report(self.acme, ["campaign", "impressions", "clicks", "cost"], slug="acme-campaigns")
        self.jane = client_user(self.ssg.company, "jane@ssg.example", "Jane Rahman")
        self.bob = client_user(self.acme.company, "bob@acme.example", "Bob Khan")

    def sign_in(self, email="jane@ssg.example", password=PASSWORD, client=None, **more):
        return (client or self.client).post("/login/", {"email": email, "password": password, **more})

    def csv_rows(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"), "the file starts with a byte-order mark")
        return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


@two_hosts
class TenantIsolationTests(PortalCase):
    """Review focus 1: a client only ever gets their own company's shared reports."""

    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_another_companys_report_page_is_404(self):
        response = self.client.get("/reports/acme-campaigns/")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"Acme", response.content)
        self.assertNotIn(b"55", response.content)

    def test_another_companys_csv_is_404(self):
        response = self.client.get("/reports/acme-campaigns/download.csv")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"Acme", response.content)
        self.assertNotIn("attachment", response.get("Content-Disposition", ""))

    def test_a_report_of_another_company_looks_exactly_like_one_that_does_not_exist(self):
        for ending in ("", "download.csv"):
            theirs = self.client.get(f"/reports/acme-campaigns/{ending}")
            missing = self.client.get(f"/reports/no-such-report/{ending}")
            self.assertEqual((theirs.status_code, theirs.content), (missing.status_code, missing.content))
            self.assertEqual(theirs.status_code, 404)

    def test_the_dashboard_shows_only_the_own_company(self):
        response = self.client.get("/")
        self.assertContains(response, "Super Star Group")
        self.assertContains(response, "Google Ads")
        self.assertContains(response, 'href="/reports/ssg-campaigns/"')
        for text in ("Acme", "Meta Ads", "acme-campaigns", "55,555", "55555", "4,444", "31,337", "31337"):
            self.assertNotContains(response, text)

    def test_the_own_report_opens(self):
        response = self.client.get("/reports/ssg-campaigns/")
        self.assertContains(response, "SSG Fan Sale")
        self.assertNotContains(response, "Acme")
        rows = self.csv_rows(self.client.get("/reports/ssg-campaigns/download.csv"))
        self.assertEqual(rows, [["Campaign", "Impressions", "Clicks"], ["SSG Fan Sale", "12345", "678"]])

    def test_a_report_that_is_not_shared_is_404_and_not_listed(self):
        Report.objects.filter(pk=self.ssg_report.pk).update(is_shared=False)
        self.assertEqual(self.client.get("/reports/ssg-campaigns/").status_code, 404)
        self.assertEqual(self.client.get("/reports/ssg-campaigns/download.csv").status_code, 404)
        response = self.client.get("/")
        self.assertNotContains(response, "ssg-campaigns")
        # Its service has no other report open to Jane, so the service is not listed either.
        self.assertNotContains(response, "Google Ads")
        self.assertNotContains(response, "12,345")

    def test_narrowed_access_hides_the_other_reports_and_their_services(self):
        meta = make.service("Super Star Group", kind=Service.META_ADS, title="Facebook and Instagram")
        make.row(make.campaign(self.source, "SSG Reels", service=meta), self.today, impressions=777, clicks=77)
        make.report(meta, ["campaign", "impressions", "clicks"], slug="ssg-meta")
        # With no access rows Jane opens every shared report of her company.
        self.assertContains(self.client.get("/"), "Facebook and Instagram")
        self.assertEqual(self.client.get("/reports/ssg-meta/").status_code, 200)

        ReportAccess.objects.create(user=self.jane, report=self.ssg_report)
        self.assertEqual(self.client.get("/reports/ssg-meta/").status_code, 404)
        self.assertEqual(self.client.get("/reports/ssg-meta/download.csv").status_code, 404)
        response = self.client.get("/")
        self.assertContains(response, "Google Ads")
        for text in ("Facebook and Instagram", "ssg-meta", "777"):
            self.assertNotContains(response, text)
        self.assertEqual(self.client.get("/reports/ssg-campaigns/").status_code, 200)
        self.assertNotContains(self.client.get("/reports/ssg-campaigns/"), "Facebook and Instagram")

    def test_an_access_row_for_another_companys_report_opens_nothing(self):
        ReportAccess.objects.create(user=self.jane, report=self.acme_report)
        self.assertEqual(self.client.get("/reports/acme-campaigns/").status_code, 404)
        self.assertEqual(self.client.get("/reports/acme-campaigns/download.csv").status_code, 404)
        self.assertNotContains(self.client.get("/"), "Acme")

    def test_a_service_with_no_open_report_is_not_listed(self):
        seo = make.service("Super Star Group", kind=Service.SEO, title="Search engine work")
        self.assertNotContains(self.client.get("/"), "Search engine work")
        make.report(seo, ["campaign", "clicks"], slug="seo-draft", shared=False)
        self.assertNotContains(self.client.get("/"), "Search engine work")

    def test_a_report_of_a_service_that_was_switched_off_is_gone(self):
        Service.objects.filter(pk=self.ssg.pk).update(is_active=False)
        self.assertEqual(self.client.get("/reports/ssg-campaigns/").status_code, 404)
        self.assertNotContains(self.client.get("/"), "Google Ads")

    def test_campaigns_nobody_assigned_are_shown_to_nobody(self):
        make.row(make.campaign(self.source, "Waiting for a home"), self.today, impressions=424242, clicks=4242)
        for path in ("/", "/reports/ssg-campaigns/", "/reports/ssg-campaigns/download.csv"):
            response = self.client.get(path)
            self.assertNotContains(response, "Waiting for a home")
            self.assertNotContains(response, "4242")
            self.assertNotContains(response, "424,242")

    def test_the_other_client_sees_the_mirror_image(self):
        bob = Client(headers={"host": PORTAL})
        self.sign_in("bob@acme.example", client=bob)
        self.assertEqual(bob.get("/reports/ssg-campaigns/").status_code, 404)
        self.assertEqual(bob.get("/reports/ssg-campaigns/download.csv").status_code, 404)
        self.assertContains(bob.get("/reports/acme-campaigns/"), "Acme Bulbs")
        self.assertNotContains(bob.get("/"), "Super Star")


@two_hosts
class SignedOutTests(PortalCase):
    def test_every_page_sends_a_signed_out_visitor_to_the_login_page(self):
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)
        for path in (
            "/profile/", "/reports/ssg-campaigns/", "/reports/ssg-campaigns/download.csv",
            "/reports/acme-campaigns/", "/reports/no-such-report/", "/reports/no-such-report/download.csv",
        ):
            response = self.client.get(path)
            self.assertRedirects(response, f"/login/?next={path}", fetch_redirect_response=False)
            self.assertEqual(response.content, b"")
        self.assertRedirects(self.client.post("/profile/", {"form": "name", "name": "X"}), "/login/", fetch_redirect_response=False)

    def test_signed_out_nothing_is_changed_by_a_post(self):
        self.client.post("/profile/", {"form": "name", "name": "Someone else"})
        self.jane.refresh_from_db()
        self.assertEqual(self.jane.name, "Jane Rahman")


@two_hosts
class HiddenColumnTests(PortalCase):
    """Review focus 2: a column the owner did not share never leaves the server."""

    def setUp(self):
        super().setUp()
        self.sign_in()

    def assert_no_cost(self, response):
        self.assertEqual(response.status_code, 200)
        text = response.content.decode("utf-8-sig")
        for spelling in SECRET_COST_SPELLINGS:
            self.assertNotIn(spelling, text)
        for word in ("Cost", "cost", "CPC", "BDT"):
            self.assertNotIn(word, text)

    def test_the_report_page_has_no_cost(self):
        response = self.client.get("/reports/ssg-campaigns/")
        self.assertContains(response, "12,345")
        self.assertContains(response, "678")
        self.assert_no_cost(response)

    def test_the_csv_has_no_cost(self):
        response = self.client.get("/reports/ssg-campaigns/download.csv")
        self.assert_no_cost(response)
        self.assertEqual(self.csv_rows(response)[0], ["Campaign", "Impressions", "Clicks"])

    def test_the_dashboard_has_no_cost_card_and_no_cost_number(self):
        response = self.client.get("/")
        self.assertContains(response, "12,345")
        self.assert_no_cost(response)

    def test_every_date_range_and_sort_order_still_has_no_cost(self):
        for query in ("?range=today", "?range=7", "?range=90", f"?from={self.today}&to={self.today}", "?sort=cost", "?sort=-cost", "?sort=cpc"):
            for path in ("/", "/reports/ssg-campaigns/", "/reports/ssg-campaigns/download.csv"):
                self.assert_no_cost(self.client.get(path + query))

    def test_a_hidden_column_cannot_be_used_to_put_the_rows_in_order(self):
        cheap = make.campaign(self.source, "SSG Zebra", service=self.ssg)
        make.row(cheap, self.today, impressions=10, clicks=1, cost="1")
        by_name = self.csv_rows(self.client.get("/reports/ssg-campaigns/download.csv"))
        self.assertEqual([row[0] for row in by_name[1:]], ["SSG Fan Sale", "SSG Zebra"])
        for sort in ("cost", "-cost", "cpc", "-cpc", "conversions", "-conversions", "password"):
            rows = self.csv_rows(self.client.get(f"/reports/ssg-campaigns/download.csv?sort={sort}"))
            self.assertEqual(rows, by_name, sort)
            page = self.client.get(f"/reports/ssg-campaigns/?sort={sort}").content.decode()
            self.assertLess(page.index("SSG Fan Sale"), page.index("SSG Zebra"), sort)

    def test_a_shared_cost_is_shown_with_its_currency(self):
        bob = Client(headers={"host": PORTAL})
        self.sign_in("bob@acme.example", client=bob)
        for path in ("/", "/reports/acme-campaigns/"):
            response = bob.get(path)
            self.assertContains(response, "31,337.77")
            self.assertContains(response, "BDT")
            self.assertContains(response, "Cost")
        self.assertEqual(self.csv_rows(bob.get("/reports/acme-campaigns/download.csv")), [
            ["Campaign", "Impressions", "Clicks", "Cost (BDT)"],
            ["Acme Bulbs", "55555", "4444", "31337.77"],
        ])

    def test_the_dashboard_shows_a_number_only_if_some_open_report_shares_it(self):
        # A second report of the same service shares the cost, but Jane may not open it.
        with_cost = make.report(self.ssg, ["campaign", "cost"], slug="ssg-money")
        ReportAccess.objects.create(user=self.jane, report=self.ssg_report)
        self.assert_no_cost(self.client.get("/"))
        # Once she may open it, the dashboard has the cost too.
        ReportAccess.objects.create(user=self.jane, report=with_cost)
        self.assertContains(self.client.get("/"), "98,765.43")


@two_hosts
class LoginTests(PortalCase):
    def test_sign_in_and_sign_out(self):
        self.assertRedirects(self.sign_in(), "/", fetch_redirect_response=False)
        response = self.client.get("/")
        self.assertContains(response, "Super Star Group")
        self.jane.refresh_from_db()
        self.assertIsNotNone(self.jane.last_login)

        self.assertRedirects(self.client.post("/logout/"), "/login/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)
        self.assertNotIn("portal_user", self.client.session)

    def test_the_email_may_be_typed_in_any_case(self):
        self.assertRedirects(self.sign_in("  Jane@SSG.example "), "/", fetch_redirect_response=False)

    def test_a_link_to_sign_out_does_not_sign_out(self):
        self.sign_in()
        self.client.get("/logout/")
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_a_client_is_never_a_django_user(self):
        self.sign_in()
        session = self.client.session
        self.assertEqual(session["portal_user"], self.jane.pk)
        self.assertNotIn("_auth_user_id", session)
        self.assertEqual(User.objects.count(), 0)

    def test_a_client_session_opens_nothing_in_the_back_office(self):
        self.sign_in()
        back_office = Client(headers={"host": ADMIN})
        back_office.cookies[settings.SESSION_COOKIE_NAME] = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        response = back_office.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/admin-signin/"), response["Location"])
        self.assertNotEqual(back_office.get("/admin/").status_code, 200)
        self.assertEqual(back_office.get("/profile/").status_code, 404)

    def test_the_session_cookie_is_for_this_host_only(self):
        self.sign_in()
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        self.assertEqual(cookie["domain"], "")
        self.assertTrue(cookie["httponly"])

    def test_unknown_email_and_wrong_password_get_the_same_answer(self):
        wrong_password = self.sign_in(password="not-the-password")
        unknown_email = self.sign_in("nobody@ssg.example", password="not-the-password")
        for response in (wrong_password, unknown_email):
            self.assertContains(response, WRONG)
            self.assertNotIn("portal_user", self.client.session)
        strip = lambda response, email: response.content.decode().replace(email, "")  # noqa: E731
        self.assertEqual(
            self.strip_token(strip(wrong_password, "jane@ssg.example")),
            self.strip_token(strip(unknown_email, "nobody@ssg.example")),
        )

    def strip_token(self, page):
        import re

        return re.sub(r'name="csrfmiddlewaretoken" value="[^"]+"', "", page)

    def test_an_inactive_user_cannot_sign_in(self):
        ClientUser.objects.filter(pk=self.jane.pk).update(is_active=False)
        self.assertContains(self.sign_in(), WRONG)
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)

    def test_a_user_of_a_company_that_was_switched_off_cannot_sign_in(self):
        self.ssg.company.is_active = False
        self.ssg.company.save()
        self.assertContains(self.sign_in(), WRONG)
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)

    def test_a_user_without_a_password_cannot_sign_in(self):
        ClientUser.objects.filter(pk=self.jane.pk).update(password="")
        self.assertContains(self.sign_in(password=""), WRONG)
        self.assertContains(self.sign_in(password="anything-at-all"), WRONG)

    def test_a_session_stops_working_when_the_user_is_deactivated(self):
        self.sign_in()
        self.assertEqual(self.client.get("/").status_code, 200)
        ClientUser.objects.filter(pk=self.jane.pk).update(is_active=False)
        for path in ("/", "/reports/ssg-campaigns/", "/reports/ssg-campaigns/download.csv", "/profile/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response["Location"].startswith("/login/"), path)
        # Switching the user on again does not bring the old session back.
        ClientUser.objects.filter(pk=self.jane.pk).update(is_active=True)
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)

    def test_a_session_stops_working_when_the_owner_sets_a_new_password(self):
        self.sign_in()
        self.jane.set_password("set-by-the-owner-99")
        self.jane.save()
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)

    def test_five_wrong_passwords_lock_the_login_even_for_the_right_one(self):
        for _ in range(5):
            self.assertContains(self.sign_in(password="wrong-password"), WRONG)
        response = self.sign_in()
        self.assertContains(response, LOCKED)
        self.assertNotContains(response, WRONG)
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)
        self.assertContains(self.sign_in(password="wrong-password"), LOCKED)

    def test_four_wrong_passwords_do_not_lock(self):
        for _ in range(4):
            self.sign_in(password="wrong-password")
        self.assertRedirects(self.sign_in(), "/", fetch_redirect_response=False)

    def test_signing_in_starts_the_count_again(self):
        for _ in range(4):
            self.sign_in(password="wrong-password")
        self.sign_in()
        self.client.post("/logout/")
        for _ in range(4):
            self.assertContains(self.sign_in(password="wrong-password"), WRONG)
        self.assertRedirects(self.sign_in(), "/", fetch_redirect_response=False)

    def test_the_lock_is_per_email_and_per_address(self):
        for _ in range(5):
            self.sign_in(password="wrong-password")
        self.assertContains(self.sign_in(), LOCKED)
        # Another person at the same address is not locked out.
        bob = Client(headers={"host": PORTAL})
        self.assertRedirects(self.sign_in("bob@acme.example", client=bob), "/", fetch_redirect_response=False)
        # And Jane can sign in from somewhere else.
        elsewhere = Client(headers={"host": PORTAL, "x-forwarded-for": "203.0.113.9"})
        self.assertRedirects(self.sign_in(client=elsewhere), "/", fetch_redirect_response=False)

    def test_an_unknown_email_is_locked_the_same_way(self):
        for _ in range(5):
            self.assertContains(self.sign_in("nobody@ssg.example", password="wrong-password"), WRONG)
        self.assertContains(self.sign_in("nobody@ssg.example", password="wrong-password"), LOCKED)

    def test_the_lock_ends_after_fifteen_minutes(self):
        with mock.patch("portal.auth.now", return_value=1_000_000.0):
            for _ in range(5):
                self.sign_in(password="wrong-password")
            self.assertContains(self.sign_in(), LOCKED)
        with mock.patch("portal.auth.now", return_value=1_000_000.0 + 14 * 60):
            self.assertContains(self.sign_in(), LOCKED)
        with mock.patch("portal.auth.now", return_value=1_000_000.0 + 15 * 60 + 1):
            self.assertRedirects(self.sign_in(), "/", fetch_redirect_response=False)

    def test_the_session_id_changes_at_sign_in(self):
        session = self.client.session
        session["seen"] = "before"
        session.save()
        before = session.session_key
        self.assertTrue(Session.objects.filter(session_key=before).exists())
        self.sign_in()
        after = self.client.session.session_key
        self.assertNotEqual(before, after)
        self.assertFalse(Session.objects.filter(session_key=before).exists())

    def test_next_is_followed_only_to_a_page_of_this_site(self):
        response = self.client.get("/login/?next=/reports/ssg-campaigns/")
        self.assertContains(response, 'name="next" value="/reports/ssg-campaigns/"')
        self.assertRedirects(self.sign_in(next="/reports/ssg-campaigns/?range=7"), "/reports/ssg-campaigns/?range=7", fetch_redirect_response=False)
        for bad in ("https://evil.example/", "//evil.example/", "/\\evil.example", "http:evil.example", "javascript:alert(1)", "evil.example", "///evil.example"):
            self.client.post("/logout/")
            self.assertRedirects(self.sign_in(next=bad), "/", fetch_redirect_response=False, msg_prefix=bad)
            self.client.post("/logout/")
            response = self.client.post(f"/login/?next={bad}", {"email": "jane@ssg.example", "password": PASSWORD})
            self.assertRedirects(response, "/", fetch_redirect_response=False, msg_prefix=bad)
            self.client.post("/logout/")
            self.assertNotContains(self.client.get("/login/", {"next": bad}), "evil")

    def test_the_login_page_sends_a_signed_in_client_on(self):
        self.sign_in()
        self.assertRedirects(self.client.get("/login/"), "/", fetch_redirect_response=False)


@two_hosts
class ForcedPasswordChangeTests(PortalCase):
    """The owner set the password: the client picks their own before seeing anything."""

    def setUp(self):
        super().setUp()
        ClientUser.objects.filter(pk=self.jane.pk).update(must_change_password=True)
        self.sign_in()

    def change(self, current=PASSWORD, new=NEW_PASSWORD, again=None, client=None):
        return (client or self.client).post("/profile/", {
            "form": "password", "current_password": current, "new_password": new,
            "new_password_again": new if again is None else again,
        })

    def assert_not_changed(self, response, message):
        self.assertContains(response, message)
        self.jane.refresh_from_db()
        self.assertTrue(self.jane.check_password(PASSWORD))
        self.assertTrue(self.jane.must_change_password)

    def test_every_page_leads_to_the_profile_page(self):
        for path in ("/", "/reports/ssg-campaigns/", "/reports/ssg-campaigns/download.csv", "/reports/acme-campaigns/", "/reports/no-such-report/"):
            response = self.client.get(path)
            self.assertRedirects(response, "/profile/", fetch_redirect_response=False, msg_prefix=path)
            self.assertEqual(response.content, b"")
        response = self.client.get("/profile/")
        self.assertContains(response, "Choose a password of your own")
        self.assertNotContains(response, "12,345")

    def test_changing_the_name_is_not_a_way_out(self):
        self.client.post("/profile/", {"form": "name", "name": "Jane R."})
        self.assertRedirects(self.client.get("/"), "/profile/", fetch_redirect_response=False)

    def test_the_current_password_is_needed(self):
        self.assert_not_changed(self.change(current="not-the-password"), "The current password is not right.")
        self.assert_not_changed(self.change(current=""), "The current password is not right.")
        self.assertRedirects(self.client.get("/"), "/profile/", fetch_redirect_response=False)

    def test_weak_passwords_are_refused(self):
        self.assert_not_changed(self.change(new="short-9ch"), "at least 10 characters")
        self.assert_not_changed(self.change(new="48151623420815"), "entirely numeric")
        self.assert_not_changed(self.change(new="password123"), "too common")
        self.assert_not_changed(self.change(new="jane@ssg.example"), "too similar")
        self.assert_not_changed(self.change(new=PASSWORD), "different from the current one")
        self.assert_not_changed(self.change(again="window-garden-7756"), "The two new passwords are not the same.")
        self.assert_not_changed(self.change(new=""), "Type a new password.")

    def test_a_new_password_opens_the_site(self):
        before = self.client.session.session_key
        self.assertRedirects(self.change(), "/", fetch_redirect_response=False)
        self.jane.refresh_from_db()
        self.assertFalse(self.jane.must_change_password)
        self.assertTrue(self.jane.check_password(NEW_PASSWORD))
        self.assertFalse(self.jane.check_password(PASSWORD))
        # Still signed in, under a new session id.
        self.assertContains(self.client.get("/"), "12,345")
        self.assertNotEqual(self.client.session.session_key, before)

        self.client.post("/logout/")
        self.assertContains(self.sign_in(), WRONG)
        self.assertRedirects(self.sign_in(password=NEW_PASSWORD), "/", fetch_redirect_response=False)

    def test_the_new_password_is_never_sent_back(self):
        response = self.change(new="short-9ch")
        self.assertNotContains(response, "short-9ch")
        self.assertNotContains(response, PASSWORD)

    def test_changing_the_password_ends_the_other_sessions(self):
        other = Client(headers={"host": PORTAL})
        self.sign_in(client=other)
        self.change()
        self.assertRedirects(other.get("/"), "/login/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_five_wrong_current_passwords_lock_the_change(self):
        for _ in range(5):
            self.assertContains(self.change(current="not-the-password"), "The current password is not right.")
        self.assert_not_changed(self.change(), "Too many attempts")


@two_hosts
class ProfileTests(PortalCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_the_profile_page(self):
        response = self.client.get("/profile/")
        self.assertContains(response, "jane@ssg.example")
        self.assertContains(response, 'value="Jane Rahman"')
        self.assertNotContains(response, "Choose a password of your own")
        self.assertNotContains(response, "pbkdf2")
        self.assertNotContains(response, self.jane.password)

    def test_changing_the_name(self):
        response = self.client.post("/profile/", {"form": "name", "name": "  Jane R. Chowdhury ", "email": "boss@acme.example", "company": self.acme.company_id})
        self.assertRedirects(response, "/profile/", fetch_redirect_response=False)
        self.jane.refresh_from_db()
        self.assertEqual(self.jane.name, "Jane R. Chowdhury")
        # Nothing else can be changed from here.
        self.assertEqual(self.jane.email, "jane@ssg.example")
        self.assertEqual(self.jane.company, self.ssg.company)
        self.assertTrue(self.jane.check_password(PASSWORD))
        self.assertContains(self.client.get("/profile/"), "Jane R. Chowdhury")

    def test_a_name_that_is_too_long_is_refused(self):
        response = self.client.post("/profile/", {"form": "name", "name": "x" * 201})
        self.assertContains(response, "200")
        self.jane.refresh_from_db()
        self.assertEqual(self.jane.name, "Jane Rahman")

    def test_a_password_change_by_choice_needs_the_current_password_too(self):
        data = {"form": "password", "current_password": "nope", "new_password": NEW_PASSWORD, "new_password_again": NEW_PASSWORD}
        self.assertContains(self.client.post("/profile/", data), "The current password is not right.")
        self.assertContains(self.client.post("/profile/", {**data, "current_password": ""}), "The current password is not right.")
        self.jane.refresh_from_db()
        self.assertTrue(self.jane.check_password(PASSWORD))
        self.assertRedirects(self.client.post("/profile/", {**data, "current_password": PASSWORD}), "/profile/", fetch_redirect_response=False)
        self.jane.refresh_from_db()
        self.assertTrue(self.jane.check_password(NEW_PASSWORD))
        self.assertContains(self.client.get("/profile/"), "Your password is changed.")


@two_hosts
class LayoutTests(PortalCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_the_sidebar_and_the_top_bar(self):
        seo = make.service("Super Star Group", kind=Service.META_ADS, title="Facebook and Instagram")
        make.report(seo, ["campaign", "clicks"], slug="ssg-meta")
        for path in ("/", "/reports/ssg-campaigns/", "/profile/"):
            page = self.client.get(path).content.decode()
            self.assertIn('class="badge-panel">Analytics<', page)
            self.assertIn("<strong>Super Star Group</strong>", page)
            self.assertIn('<span class="avatar">JR</span>', page)
            menu = page[page.index('<nav class="side-nav"'):page.index("</nav>")]
            places = [menu.index(text) for text in ("Dashboard", "Facebook and Instagram", "Google Ads", "Profile", "Sign out")]
            self.assertEqual(places, sorted(places), path)
            self.assertIn('href="/reports/ssg-meta/"', menu)
            self.assertIn('href="/reports/ssg-campaigns/"', menu)
            self.assertIn('action="/logout/"', menu)
            self.assertNotIn("Acme", page)
            self.assertNotIn("Meta Ads", page)

    def test_no_page_offers_to_make_an_account(self):
        pages = [self.client.get(path) for path in ("/", "/reports/ssg-campaigns/", "/profile/", "/reports/ssg-campaigns/?range=today")]
        self.client.post("/logout/")
        pages.append(self.client.get("/login/"))
        pages.append(self.sign_in(password="wrong-password"))
        ClientUser.objects.filter(pk=self.jane.pk).update(must_change_password=True)
        self.sign_in()
        pages.append(self.client.get("/profile/"))
        self.assertEqual(len(pages), 7)
        for response in pages:
            self.assertEqual(response.status_code, 200)
            text = response.content.decode().lower()
            for words in ("register", "sign up", "signup", "sign-up", "create account", "create an account", "forgot password", "reset your password"):
                self.assertNotIn(words, text)

    def test_signed_in_pages_are_not_kept_by_the_browser(self):
        for path in ("/", "/reports/ssg-campaigns/", "/reports/ssg-campaigns/download.csv", "/profile/"):
            response = self.client.get(path)
            self.assertIn("no-store", response["Cache-Control"], path)
        # htmx keeps no copy of a signed-in page for the Back button either.
        self.assertContains(self.client.get("/"), 'hx-history="false"')


@two_hosts
class DashboardTests(PortalCase):
    def setUp(self):
        super().setUp()
        self.sign_in("bob@acme.example")

    def test_stat_cards_and_the_services_table(self):
        synced = datetime(2026, 11, 26, 8, 30, tzinfo=tz.utc)
        DataSource.objects.filter(pk=self.source.pk).update(last_sync_at=synced)
        response = self.client.get("/")
        self.assertContains(response, "<h1>Dashboard</h1>")
        for text in ("Impressions", "Clicks", "Cost", "55,555", "4,444", "31,337.77", "BDT", "Meta Ads", "Last updated"):
            self.assertContains(response, text)
        self.assertContains(response, 'href="/reports/acme-campaigns/"')
        self.assertContains(response, dateformat.format(timezone.localtime(synced), "j M Y, H:i"))
        self.assertContains(response, 'class="stat"', count=3)

    def test_the_date_range_buttons(self):
        make.row(self.bulbs, self.today - timedelta(days=10), impressions=1000, clicks=100, cost="0.23")
        response = self.client.get("/")
        for label in ("Today", "7 days", "30 days", "90 days", "Custom"):
            self.assertContains(response, label)
        self.assertContains(response, 'type="date"', count=2)
        self.assertContains(response, "56,555")  # the last 30 days, when nothing is chosen
        self.assertContains(response, "31,338.00")
        self.assertContains(self.client.get("/?range=7"), "55,555")
        self.assertContains(self.client.get("/?range=90"), "56,555")
        ten_days_ago = self.today - timedelta(days=10)
        response = self.client.get(f"/?from={ten_days_ago}&to={ten_days_ago}")
        self.assertContains(response, "1,000")
        self.assertContains(response, "0.23")
        self.assertNotContains(response, "55,555")
        # Dates that make no sense fall back to the last 30 days.
        self.assertContains(self.client.get("/?from=yesterday&to=2026-99-99"), "56,555")

    def test_a_range_with_no_data_shows_zeros_not_an_error(self):
        long_ago = self.today - timedelta(days=400)
        response = self.client.get(f"/?from={long_ago}&to={long_ago}")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "55,555")
        self.assertContains(response, "Meta Ads")

    def test_a_client_with_no_report_gets_a_friendly_page(self):
        Report.objects.update(is_shared=False)
        response = self.client.get("/")
        self.assertContains(response, "No reports have been shared with you yet")
        self.assertNotContains(response, "55,555")

    def test_costs_in_two_currencies_are_never_added_together(self):
        google = make.service("Acme Ltd", title="Google Ads for Acme")
        dollars = make.source(account_id="999-000-1111", currency="USD")
        make.row(make.campaign(dollars, "Acme US", service=google), self.today, impressions=10, clicks=2, cost="250.5", currency="USD")
        make.report(google, ["campaign", "cost"], slug="acme-google")
        response = self.client.get("/")
        self.assertContains(response, "31,337.77")
        self.assertContains(response, "250.50")
        self.assertContains(response, "USD")
        self.assertNotContains(response, "31,588.27")


@two_hosts
class ReportPageTests(PortalCase):
    def setUp(self):
        super().setUp()
        self.lamps = make.campaign(self.source, "Acme Lamps", service=self.acme)
        make.row(self.lamps, self.today, impressions=100, clicks=9000, cost="5")
        self.sign_in("bob@acme.example")

    def order(self, query=""):
        page = self.client.get("/reports/acme-campaigns/" + query).content.decode()
        table = page[page.index("<tbody"):page.index("</tbody>")]
        return sorted(("Acme Bulbs", "Acme Lamps"), key=table.index)

    def test_the_report_page(self):
        synced = datetime(2026, 11, 26, 8, 30, tzinfo=tz.utc)
        DataSource.objects.filter(pk=self.source.pk).update(last_sync_at=synced)
        Report.objects.filter(pk=self.acme_report.pk).update(title="Campaigns this month")
        response = self.client.get("/reports/acme-campaigns/")
        self.assertContains(response, "<h1>Campaigns this month</h1>")
        for text in ("Acme Bulbs", "55,555", "4,444", "31,337.77", "BDT", "Total", "55,655", "13,444", "31,342.77", "Download CSV"):
            self.assertContains(response, text)
        self.assertContains(response, "Last updated " + dateformat.format(timezone.localtime(synced), "j M Y, H:i"))
        for label in ("Today", "7 days", "30 days", "90 days", "Custom"):
            self.assertContains(response, label)
        self.assertContains(response, 'href="/reports/acme-campaigns/download.csv"')

    def test_a_report_says_so_when_no_update_time_is_known(self):
        self.assertContains(self.client.get("/reports/acme-campaigns/"), "Last updated: not known yet")

    def test_rows_are_sorted_by_the_column_that_was_clicked(self):
        self.assertEqual(self.order(), ["Acme Bulbs", "Acme Lamps"])
        self.assertEqual(self.order("?sort=-clicks"), ["Acme Lamps", "Acme Bulbs"])
        self.assertEqual(self.order("?sort=clicks"), ["Acme Bulbs", "Acme Lamps"])
        self.assertEqual(self.order("?sort=-impressions"), ["Acme Bulbs", "Acme Lamps"])
        self.assertEqual(self.order("?sort=cost"), ["Acme Lamps", "Acme Bulbs"])
        self.assertEqual(self.order("?sort=-campaign"), ["Acme Lamps", "Acme Bulbs"])
        self.assertEqual(self.order("?sort=nonsense"), ["Acme Bulbs", "Acme Lamps"])
        self.assertEqual(self.order("?sort=--clicks"), ["Acme Bulbs", "Acme Lamps"])

    def test_column_headings_are_links_that_sort(self):
        response = self.client.get("/reports/acme-campaigns/?range=7")
        # A number column starts with the biggest first, a name column with A.
        self.assertContains(response, 'href="?range=7&amp;sort=-clicks"')
        self.assertContains(response, 'href="?range=7&amp;sort=campaign"')
        response = self.client.get("/reports/acme-campaigns/?range=7&sort=-clicks")
        self.assertContains(response, 'href="?range=7&amp;sort=clicks"')
        self.assertContains(response, 'aria-sort="descending"')
        # The range buttons and the download keep the order.
        self.assertContains(response, 'href="?range=90&amp;sort=-clicks"')
        self.assertContains(response, 'href="/reports/acme-campaigns/download.csv?range=7&amp;sort=-clicks"')

    def test_the_date_range(self):
        old = self.today - timedelta(days=40)
        make.row(self.bulbs, old, impressions=7, clicks=3, cost="1")
        self.assertNotContains(self.client.get("/reports/acme-campaigns/"), "55,662")
        self.assertContains(self.client.get("/reports/acme-campaigns/?range=90"), "55,662")
        response = self.client.get(f"/reports/acme-campaigns/?from={old}&to={old}")
        self.assertContains(response, "Acme Bulbs")
        self.assertNotContains(response, "Acme Lamps")
        self.assertContains(response, f'value="{old}"', count=2)
        self.assertContains(response, f'href="/reports/acme-campaigns/download.csv?from={old}&amp;to={old}"')

    def test_no_data_for_the_dates_gets_a_friendly_message(self):
        long_ago = self.today - timedelta(days=400)
        response = self.client.get(f"/reports/acme-campaigns/?from={long_ago}&to={long_ago}")
        self.assertContains(response, "No data for these dates")
        self.assertNotContains(response, "<tbody")
        self.assertNotContains(response, "Acme Bulbs")

    def test_a_report_with_no_columns_gets_a_friendly_message(self):
        Report.objects.filter(pk=self.acme_report.pk).update(columns=[])
        response = self.client.get("/reports/acme-campaigns/")
        self.assertContains(response, "nothing to show yet")
        self.assertNotContains(response, "Acme Bulbs")

    def test_every_column_is_shown_in_a_readable_way(self):
        day = self.today
        make.row(self.lamps, day - timedelta(days=1), "Desk", "Video ad", url="https://acme.example/lamps", impressions=2000, clicks=50, cost="1234.5", conversions="2.5")
        Report.objects.filter(pk=self.acme_report.pk).update(
            level=Report.AD, columns=["day", "campaign", "ad_group", "ad", "final_url", "impressions", "clicks", "ctr", "cost", "cpc", "conversions"],
        )
        response = self.client.get("/reports/acme-campaigns/")
        for text in (
            dateformat.format(day - timedelta(days=1), "j M Y"), "Desk", "Video ad", 'href="https://acme.example/lamps"',
            "2,000", "2.50%", "1,234.50", "24.69", "2.5", "Date", "Ad group / ad set", "Link", "CTR", "CPC", "Conversions",
        ):
            self.assertContains(response, text)
        self.assertNotContains(response, "1234.5")

    def test_text_from_a_campaign_is_never_run_as_html_or_as_a_link(self):
        nasty = make.campaign(self.source, '<script>alert("x")</script>', service=self.acme)
        make.row(nasty, self.today, "g", "a", url="javascript:alert(1)", impressions=1)
        Report.objects.filter(pk=self.acme_report.pk).update(level=Report.AD, columns=["campaign", "final_url", "impressions"])
        response = self.client.get("/reports/acme-campaigns/")
        self.assertNotContains(response, "<script>alert")
        self.assertContains(response, "&lt;script&gt;alert")
        self.assertNotContains(response, 'href="javascript:')

    def test_reports_of_the_same_service_are_one_click_apart(self):
        make.report(self.acme, ["placement", "clicks"], level=Report.PLACEMENT, slug="acme-placements")
        response = self.client.get("/reports/acme-campaigns/")
        self.assertContains(response, 'href="/reports/acme-placements/"')
        self.assertNotContains(response, "ssg-campaigns")


@two_hosts
class CsvDownloadTests(PortalCase):
    def setUp(self):
        super().setUp()
        self.sign_in("bob@acme.example")

    def test_the_file_is_a_download_named_after_the_report_and_the_dates(self):
        response = self.client.get("/reports/acme-campaigns/download.csv?range=7")
        first = self.today - timedelta(days=6)
        self.assertEqual(response["Content-Disposition"], f'attachment; filename="acme-campaigns-{first}-to-{self.today}.csv"')
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(self.csv_rows(response), [
            ["Campaign", "Impressions", "Clicks", "Cost (BDT)"],
            ["Acme Bulbs", "55555", "4444", "31337.77"],
        ])

    def test_the_file_has_the_chosen_dates_and_order(self):
        old = self.today - timedelta(days=40)
        lamps = make.campaign(self.source, "Acme Lamps", service=self.acme)
        make.row(lamps, old, impressions=100, clicks=9000, cost="5")
        self.assertEqual(len(self.csv_rows(self.client.get("/reports/acme-campaigns/download.csv"))), 2)
        rows = self.csv_rows(self.client.get("/reports/acme-campaigns/download.csv?range=90&sort=-clicks"))
        self.assertEqual([row[0] for row in rows], ["Campaign", "Acme Lamps", "Acme Bulbs"])
        response = self.client.get(f"/reports/acme-campaigns/download.csv?from={old}&to={old}")
        self.assertEqual(self.csv_rows(response)[1:], [["Acme Lamps", "100", "9000", "5.00"]])
        self.assertIn(f"acme-campaigns-{old}-to-{old}.csv", response["Content-Disposition"])

    def test_bangla_text_arrives_whole(self):
        make.row(make.campaign(self.source, "ঈদ অফার ২০২৬", service=self.acme), self.today, impressions=9)
        response = self.client.get("/reports/acme-campaigns/download.csv")
        self.assertIn(["ঈদ অফার ২০২৬", "9", "0", "0.00"], self.csv_rows(response))
        self.assertIn("ঈদ অফার ২০২৬".encode("utf-8"), response.content)

    def test_text_that_a_spreadsheet_would_run_as_a_formula_is_defused(self):
        names = ['=HYPERLINK("http://evil.example","Click")', "+8801700000000", "-2+3", "@SUM(A1:A9)", "\t=1+1", " =1+1", "Safe = name"]
        for number, name in enumerate(names):
            make.row(make.campaign(self.source, name, external_id=f"n{number}", service=self.acme), self.today, impressions=1)
        rows = self.csv_rows(self.client.get("/reports/acme-campaigns/download.csv"))
        cells = {row[0] for row in rows[1:]}
        self.assertEqual(cells, {
            "Acme Bulbs", "'=HYPERLINK(\"http://evil.example\",\"Click\")", "'+8801700000000", "'-2+3", "'@SUM(A1:A9)",
            "'\t=1+1", "' =1+1", "Safe = name",
        })
        # Our own numbers stay numbers.
        for row in rows[1:]:
            for cell in row[1:]:
                self.assertRegex(cell, r"^\d+(\.\d\d)?$")

    def test_every_column_in_the_file(self):
        make.row(self.bulbs, self.today - timedelta(days=1), "Desk", "Video ad", url="https://acme.example/lamps", impressions=2000, clicks=50, cost="1234.5", conversions="2.5")
        Report.objects.filter(pk=self.acme_report.pk).update(
            level=Report.AD, columns=["day", "campaign", "ad_group", "ad", "final_url", "impressions", "clicks", "ctr", "cost", "cpc", "conversions"],
        )
        rows = self.csv_rows(self.client.get("/reports/acme-campaigns/download.csv?sort=day"))
        self.assertEqual(rows[0], ["Date", "Campaign", "Ad group / ad set", "Ad", "Link", "Impressions", "Clicks", "CTR", "Cost (BDT)", "CPC (BDT)", "Conversions"])
        self.assertEqual(rows[1], [str(self.today - timedelta(days=1)), "Acme Bulbs", "Desk", "Video ad", "https://acme.example/lamps", "2000", "50", "2.50%", "1234.50", "24.69", "2.5"])
        # Nothing to divide by: the cell is left empty, not zero.
        idle = make.campaign(self.source, "Acme Idle", service=self.acme)
        make.row(idle, self.today, "g", "a", impressions=0, clicks=0, cost="0")
        rows = self.csv_rows(self.client.get("/reports/acme-campaigns/download.csv"))
        self.assertIn([str(self.today), "Acme Idle", "g", "a", "", "0", "0", "", "0.00", "", "0"], rows)

    def test_a_post_is_refused(self):
        self.assertEqual(self.client.post("/reports/acme-campaigns/download.csv").status_code, 405)


@two_hosts
class AdContentTests(PortalCase):
    """The Content column: an ad's own text, shown only where the owner shared it."""

    TEXT = "Headline: Quiet ceiling fans | 5 year warranty\nDescription: =Order online today"

    def setUp(self):
        super().setUp()
        MetricRow.objects.filter(campaign=self.fan).update(ad_id="31", ad_name="Fan ad", content=self.TEXT)
        self.with_content = make.report(self.ssg, ["campaign", "content", "impressions"], level="ad", slug="ssg-ads")
        self.sign_in()

    def test_the_page_shows_the_content_as_lines(self):
        page = self.client.get("/reports/ssg-ads/").content.decode()
        self.assertIn('<td class="long-text">Headline: Quiet ceiling fans | 5 year warranty\nDescription: =Order online today</td>', page)
        self.assertIn(">Content<", page)

    def test_the_download_has_it_in_one_cell(self):
        rows = self.csv_rows(self.client.get("/reports/ssg-ads/download.csv"))
        self.assertEqual(rows[0], ["Campaign", "Content", "Impressions"])
        self.assertEqual(rows[1][1], self.TEXT)

    def test_a_report_without_the_column_never_carries_the_text(self):
        make.report(self.ssg, ["campaign", "ad", "impressions"], level="ad", slug="ssg-ads-plain")
        for address in ("/reports/ssg-ads-plain/", "/reports/ssg-ads-plain/download.csv", "/reports/ssg-campaigns/", "/"):
            self.assertNotIn(b"Quiet ceiling fans", self.client.get(address).content, address)

    def test_the_other_company_cannot_open_it(self):
        self.client.post("/logout/")
        self.sign_in("bob@acme.example")
        for address in ("/reports/ssg-ads/", "/reports/ssg-ads/download.csv"):
            self.assertEqual(self.client.get(address).status_code, 404)
