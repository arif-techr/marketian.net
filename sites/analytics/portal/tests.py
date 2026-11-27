from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

User = get_user_model()

ADMIN = "admin.marketian.net"
PORTAL = "analytics.marketian.net"
two_hosts = override_settings(ADMIN_HOSTS=[ADMIN], PORTAL_HOSTS=[PORTAL], ALLOWED_HOSTS=[ADMIN, PORTAL, "localhost"])


@two_hosts
class PortalHostTests(TestCase):
    """analytics.marketian.net: the client site. Signed out, only the login page answers."""

    def setUp(self):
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
        self.assertContains(response, "That email and password don")
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)

    def test_back_office_pages_do_not_exist_here(self):
        for path in ("/companies/", "/admin-signin/", "/admin/", "/accounts/login/", "/accounts/oidc/marketian/login/", "/signout/"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_a_staff_session_means_nothing_here(self):
        self.client.force_login(User.objects.create_user("owner", "owner@marketian.net", is_staff=True))
        self.assertRedirects(self.client.get("/"), "/login/", fetch_redirect_response=False)

    def test_health_check(self):
        self.assertEqual(self.client.get("/healthz").status_code, 200)
