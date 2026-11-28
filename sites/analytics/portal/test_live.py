"""Live clicks on analytics.marketian.net: a client watches the short links of their own ads."""

from datetime import datetime, timedelta, timezone as tz
from unittest import mock

from django.core.cache import cache
from django.test import override_settings

from core import live
from core.models import LiveLink, ReportAccess

from .tests import PortalCase, two_hosts

SECRET_CLICKS = 918273  # a number only Acme's link has


def numbers(slug, **changes):
    now = datetime.now(tz.utc)
    return {
        "slug": slug, "title": f"Title of {slug}", "destination": "https://example.com/", "is_active": True, "clicks": 30, "unique": 21,
        "today": 7, "last_hour": 3, "last_5_minutes": 1, "all_time": 45, "last_click_at": now - timedelta(seconds=20), "days": [],
    } | changes


def links_answer(asked, day_from, day_to):
    """What Links would say: it knows eid-sale and acme-lamps."""
    known = {"eid-sale": numbers("eid-sale"), "acme-lamps": numbers("acme-lamps", clicks=SECRET_CLICKS, today=SECRET_CLICKS)}
    asked = [slug for slug in asked if slug]
    return {
        "links": {slug: known[slug] for slug in asked if slug in known},
        "missing": [slug for slug in asked if slug not in known],
        "now": datetime.now(tz.utc),
    }


@two_hosts
@override_settings(LINKS_INTERNAL_KEY="k" * 40, LINKS_PUBLIC_URL="https://links.marketian.net")
class LiveClicksTests(PortalCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.eid = LiveLink.objects.create(service=self.ssg, slug="eid-sale", label="Eid sale: Facebook ad")
        self.lamps = LiveLink.objects.create(service=self.acme, slug="acme-lamps", label="Acme lamps")
        patcher = mock.patch("core.live.fetch", side_effect=links_answer)
        self.fetch = patcher.start()
        self.addCleanup(patcher.stop)
        self.sign_in()

    def test_the_live_page_shows_the_clients_own_links(self):
        page = self.client.get("/live/")
        self.assertContains(page, "Eid sale: Facebook ad")
        self.assertContains(page, "https://links.marketian.net/eid-sale")
        self.assertContains(page, 'hx-trigger="every 5s"')
        self.assertContains(page, 'hx-get="/live/table/"')
        self.assertContains(page, '<td class="num live-now">1</td>', html=True)
        self.assertNotContains(page, "Acme lamps")
        self.assertNotContains(page, f"{SECRET_CLICKS:,}")
        # Links was only asked about this company's link.
        self.assertEqual(list(self.fetch.call_args.args[0]), ["eid-sale"])

    def test_the_table_refreshes_itself_with_the_same_days(self):
        table = self.client.get("/live/table/?range=today")
        self.assertEqual(table.status_code, 200)
        self.assertContains(table, 'id="live-table"')
        self.assertContains(table, 'hx-get="/live/table/?range=today"')
        self.assertNotContains(table, "<html")
        self.assertNotContains(table, "Acme lamps")
        self.assertIn("no-store", table["Cache-Control"])
        self.assertContains(self.client.get("/live/?range=today"), 'hx-get="/live/table/?range=today"')

    def test_the_sidebar_link_is_only_there_with_live_links(self):
        self.assertContains(self.client.get("/"), 'href="/live/"')
        LiveLink.objects.filter(pk=self.eid.pk).update(is_shared=False)
        self.assertNotContains(self.client.get("/"), 'href="/live/"')
        self.assertEqual(self.client.get("/live/").status_code, 404)
        self.assertEqual(self.client.get("/live/table/").status_code, 404)

    def test_a_link_of_a_switched_off_service_is_gone(self):
        self.ssg.is_active = False
        self.ssg.save()
        self.assertEqual(self.client.get("/live/").status_code, 404)

    def test_a_client_limited_to_chosen_reports_sees_only_those_services_links(self):
        other = LiveLink.objects.create(service=self.ssg, slug="winter", label="Winter")
        ReportAccess.objects.create(user=self.jane, report=self.ssg_report)
        self.assertContains(self.client.get("/live/"), "Winter")
        # Now limited to a report of another service of the same company: this service's links go.
        from core.models import Service
        from core.tests import factories as make

        seo = Service.objects.create(company=self.ssg.company, kind=Service.SEO, title="SEO")
        ReportAccess.objects.filter(user=self.jane).delete()
        ReportAccess.objects.create(user=self.jane, report=make.report(seo, ["campaign"], slug="ssg-seo"))
        self.assertEqual(self.client.get("/live/").status_code, 404)
        self.assertTrue(other.pk)

    def test_a_link_links_does_not_know_shows_dashes(self):
        LiveLink.objects.create(service=self.ssg, slug="typo", label="Mistyped link")
        page = self.client.get("/live/").content.decode()
        row = page[page.index("Mistyped link"):]
        self.assertIn('<td class="num">—</td>', row[:row.index("</tr>")])

    def test_when_links_cannot_be_asked_the_page_says_so_and_keeps_trying(self):
        self.fetch.side_effect = live.Unavailable("Links can't be reached right now.")
        page = self.client.get("/live/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Live numbers are not available right now")
        self.assertContains(page, 'hx-trigger="every 5s"')
        self.assertNotContains(page, "can't be reached")  # the reason is for staff

    def test_signed_out_the_table_sends_the_whole_page_to_the_login(self):
        self.client.post("/logout/")
        table = self.client.get("/live/table/")
        self.assertEqual((table.status_code, table["HX-Redirect"]), (204, "/login/"))
        self.assertEqual(self.client.get("/live/").status_code, 302)

    def test_a_client_who_must_change_the_password_gets_no_numbers(self):
        self.jane.must_change_password = True
        self.jane.save()
        self.assertEqual(self.client.get("/live/table/").status_code, 204)
        self.assertRedirects(self.client.get("/live/"), "/profile/")
