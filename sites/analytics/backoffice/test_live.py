"""Live links in the back office: short links of Links under a client's service."""

from datetime import datetime, timezone as tz
from unittest import mock

from django.test import override_settings

from core import live
from core.models import LiveLink
from core.tests import factories

from .tests import Screens, url


def links_answer(asked, day_from, day_to):
    known = {"eid-sale": {"slug": "eid-sale", "title": "Eid sale", "today": 7, "last_hour": 3, "is_active": True}}
    asked = [slug for slug in asked if slug]
    return {"links": {s: known[s] for s in asked if s in known}, "missing": [s for s in asked if s not in known], "now": datetime.now(tz.utc)}


@override_settings(LINKS_INTERNAL_KEY="k" * 40, LINKS_PUBLIC_URL="https://links.marketian.net")
class LiveLinkTests(Screens):
    def setUp(self):
        super().setUp()
        self.service = factories.service("Super Star Group")
        patcher = mock.patch("core.live.fetch", side_effect=links_answer)
        self.fetch = patcher.start()
        self.addCleanup(patcher.stop)

    def add(self, **changes):
        return self.post("live_link_add", {"service": self.service.pk, "slug": "eid-sale", "label": "Eid sale: Facebook ad", "is_shared": "on"} | changes)

    def test_an_empty_list_says_what_to_do(self):
        page = self.get("live_links")
        self.assertContains(page, "No live links yet")
        self.assertContains(page, url("live_link_add"))
        self.assertContains(self.get("home"), url("live_links"))  # in the sidebar

    def test_add_a_live_link_from_a_pasted_address(self):
        response = self.add(slug="https://links.marketian.net/Eid-Sale")
        self.assertRedirects(response, url("live_links"))
        link = LiveLink.objects.get()
        self.assertEqual((link.service, link.slug, link.label, link.is_shared), (self.service, "eid-sale", "Eid sale: Facebook ad", True))
        page = self.get("live_links")
        self.assertContains(page, "https://links.marketian.net/eid-sale")
        self.assertContains(page, '<td class="num">7</td>', html=True)

    def test_a_name_links_does_not_answer_for_is_refused(self):
        response = self.add(slug="someone-elses")
        self.assertContains(response, "no short link with this name among your own links")
        self.assertFalse(LiveLink.objects.exists())

    def test_nonsense_and_a_second_time_are_refused(self):
        self.assertContains(self.add(slug="not a link!"), "not a short link name")
        self.add()
        self.assertContains(self.add(), "already has that short link")
        self.assertEqual(LiveLink.objects.count(), 1)

    def test_when_links_cannot_be_asked_nothing_is_saved_unchecked(self):
        self.fetch.side_effect = live.Unavailable("Links can't be reached right now.")
        self.assertContains(self.add(), "could not be checked")
        self.assertFalse(LiveLink.objects.exists())
        self.assertContains(self.get("live_links"), "No live links yet")

    def test_without_a_key_the_page_says_how_to_switch_it_on(self):
        with self.settings(LINKS_INTERNAL_KEY=""):
            self.assertContains(self.get("live_links"), "not switched on yet")
            self.add()  # can be prepared before the key is there
        self.assertEqual(LiveLink.objects.count(), 1)

    def test_edit_hide_and_remove(self):
        self.add()
        link = LiveLink.objects.get()
        self.post("live_link_edit", {"service": self.service.pk, "slug": "eid-sale", "label": "Eid"}, link_id=link.pk)
        link.refresh_from_db()
        self.assertEqual((link.label, link.is_shared), ("Eid", False))
        self.assertContains(self.get("live_links"), "Hidden")

        asked = self.get("live_link_delete", link_id=link.pk)
        self.assertContains(asked, "Remove this live link?")
        self.assertTrue(LiveLink.objects.exists())  # looking at the page removes nothing
        self.assertRedirects(self.post("live_link_delete", link_id=link.pk), url("live_links"))
        self.assertFalse(LiveLink.objects.exists())
