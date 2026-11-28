"""The click numbers Marketian Analytics reads (shortener/internal.py)."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Click, Link

User = get_user_model()
KEY = "k" * 40


@override_settings(INTERNAL_API_KEY=KEY, ANALYTICS_LINK_OWNERS={"owner@marketian.net"}, ADMIN_EMAILS=set())
class InternalStatsTests(TestCase):
    URL = "/internal/link-stats/"

    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user("owner", "Owner@Marketian.net")
        self.stranger = User.objects.create_user("stranger", "someone@example.com")
        self.sale = Link.objects.create(owner=self.owner, slug="eid-sale", destination="https://example.com/eid", title="Eid sale", clicks=4)
        self.quiet = Link.objects.create(owner=self.owner, slug="quiet", destination="https://example.com/quiet")
        self.theirs = Link.objects.create(owner=self.stranger, slug="not-ours", destination="https://example.org/")
        now = timezone.now()
        for ago, visitor in ((timedelta(minutes=1), "a"), (timedelta(minutes=30), "a"), (timedelta(hours=30), "b"), (timedelta(days=40), "c")):
            Click.objects.create(link=self.sale, at=now - ago, visitor=visitor, device="mobile", browser="Chrome", os="Android")
        Click.objects.create(link=self.theirs, at=now, visitor="z", device="mobile", browser="Chrome", os="Android")

    def ask(self, query="?slug=eid-sale", key=KEY):
        headers = {"Authorization": f"Bearer {key}"} if key is not None else {}
        return self.client.get(self.URL + query, headers=headers)

    def test_the_numbers_of_a_link(self):
        data = self.ask().json()
        self.assertEqual(data["missing"], [])
        link = data["links"][0]
        self.assertEqual(
            (link["slug"], link["title"], link["destination"], link["is_active"]),
            ("eid-sale", "Eid sale", "https://example.com/eid", True),
        )
        self.assertEqual((link["last_5_minutes"], link["last_hour"], link["all_time"]), (1, 2, 4))
        self.assertEqual(link["clicks"], 3)  # the last 30 days: not the click of 40 days ago
        self.assertEqual(link["unique"], 2)
        self.assertEqual(sum(day["clicks"] for day in link["days"]), 3)
        self.assertIsNotNone(link["last_click_at"])

    def test_a_link_nobody_clicked_has_zeros(self):
        link = self.ask("?slug=quiet").json()["links"][0]
        self.assertEqual((link["clicks"], link["today"], link["last_hour"], link["last_click_at"], link["days"]), (0, 0, 0, None, []))

    def test_chosen_days(self):
        old = (timezone.localdate() - timedelta(days=40)).isoformat()
        link = self.ask(f"?slug=eid-sale&from={old}&to={old}").json()["links"][0]
        self.assertEqual(link["clicks"], 1)
        self.assertEqual(link["last_hour"], 2)  # the "now" numbers don't depend on the chosen days
        # Dates that make no sense fall back to the last 30 days.
        self.assertEqual(self.ask("?slug=eid-sale&from=nonsense&to=2026-13-45").json()["links"][0]["clicks"], 3)

    def test_someone_elses_link_and_an_unknown_name_are_missing(self):
        data = self.ask("?slug=Eid-Sale&slug=not-ours&slug=nothing&slug=eid-sale").json()
        self.assertEqual([link["slug"] for link in data["links"]], ["eid-sale"])
        self.assertEqual(data["missing"], ["not-ours", "nothing"])
        self.assertNotIn("example.org", str(data))

    def test_without_owners_listed_the_admin_emails_count(self):
        with self.settings(ANALYTICS_LINK_OWNERS=set(), ADMIN_EMAILS={"someone@example.com"}):
            data = self.ask("?slug=eid-sale&slug=not-ours").json()
        self.assertEqual(([link["slug"] for link in data["links"]], data["missing"]), (["not-ours"], ["eid-sale"]))

    def test_with_nobody_listed_no_link_is_answered(self):
        with self.settings(ANALYTICS_LINK_OWNERS=set(), ADMIN_EMAILS=set()):
            data = self.ask("?slug=eid-sale").json()
        self.assertEqual((data["links"], data["missing"]), ([], ["eid-sale"]))

    def test_without_the_key_there_is_nothing_here(self):
        for key in (None, "", "wrong", "k" * 39):
            self.assertEqual(self.ask(key=key).status_code, 404, key)
        self.assertEqual(self.client.get(self.URL, headers={"Authorization": "Basic " + KEY}).status_code, 404)
        with self.settings(INTERNAL_API_KEY=""):
            self.assertEqual(self.ask(key="").status_code, 404)
        self.assertEqual(self.client.post(self.URL, headers={"Authorization": "Bearer " + KEY}).status_code, 405)

    def test_internal_is_not_a_short_name(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("shortener:links"), {"destination": "https://example.com/page", "slug": "internal"})
        self.assertFalse(Link.objects.filter(slug="internal").exists())
        self.assertEqual(self.ask().headers["Cache-Control"], "no-store")
