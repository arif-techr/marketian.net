from types import SimpleNamespace

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

User = get_user_model()

ADMIN = "admin.marketian.net"
PORTAL = "analytics.marketian.net"
# The tests name their own hosts, so a local .env (admin.localhost) can't change the outcome.
two_hosts = override_settings(
    ADMIN_HOSTS=[ADMIN], PORTAL_HOSTS=[PORTAL], ALLOWED_HOSTS=[ADMIN, PORTAL, "localhost"],
    ACCOUNTS_URL="https://accounts.marketian.net",
)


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
