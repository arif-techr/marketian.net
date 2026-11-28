"""core/live.py: asking the Links site for the clicks of short links."""

import json
import urllib.error
from datetime import date
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings

from core import live

D1, D2 = date(2026, 11, 1), date(2026, 11, 28)
ANSWER = {
    "now": "2026-11-28T14:32:08+06:00", "missing": ["nothing"],
    "links": [{
        "slug": "eid-sale", "title": "Eid sale", "destination": "https://example.com/eid", "is_active": True, "clicks": 30,
        "unique": 21, "today": 7, "last_hour": 3, "last_5_minutes": 1, "all_time": 45,
        "last_click_at": "2026-11-28T14:31:50+06:00", "days": [{"day": "2026-11-28", "clicks": 7}],
    }],
}


@override_settings(LINKS_INTERNAL_KEY="k" * 40, LINKS_INTERNAL_URL="http://links:8000", LINKS_HOST="links.marketian.net",
                   LINKS_PUBLIC_URL="https://links.marketian.net")
class FetchTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_asks_links_with_the_key_and_reads_the_answer(self):
        with mock.patch("core.live.get", return_value=json.dumps(ANSWER)) as get:
            answer = live.fetch(["eid-sale", "nothing", "eid-sale", ""], D1, D2)
        address, headers = get.call_args.args
        self.assertEqual(address, "http://links:8000/internal/link-stats/?slug=eid-sale&slug=nothing&from=2026-11-01&to=2026-11-28")
        self.assertEqual(headers, {"Authorization": "Bearer " + "k" * 40, "Host": "links.marketian.net", "X-Forwarded-Proto": "https"})
        link = answer["links"]["eid-sale"]
        self.assertEqual((link["clicks"], link["today"], link["last_5_minutes"]), (30, 7, 1))
        self.assertEqual(link["last_click_at"].isoformat(), "2026-11-28T14:31:50+06:00")
        self.assertEqual(answer["missing"], ["nothing"])
        self.assertEqual(answer["now"].isoformat(), "2026-11-28T14:32:08+06:00")

    def test_an_answer_is_reused_for_a_few_seconds(self):
        with mock.patch("core.live.get", return_value=json.dumps(ANSWER)) as get:
            live.fetch(["eid-sale"], D1, D2)
            live.fetch(["eid-sale"], D1, D2)
            self.assertEqual(get.call_count, 1)
            live.fetch(["eid-sale"], D2, D2)  # other days: another question
            self.assertEqual(get.call_count, 2)

    def test_no_links_asks_nothing(self):
        with mock.patch("core.live.get") as get:
            self.assertEqual(live.fetch([], D1, D2), {"links": {}, "missing": [], "now": None})
        get.assert_not_called()

    def test_links_not_answering_is_unavailable(self):
        problems = [
            OSError("refused"), TimeoutError(), ValueError("not json"),
            urllib.error.HTTPError("http://links:8000/", 404, "Not Found", {}, None),
        ]
        for problem in problems:
            cache.clear()
            with mock.patch("core.live.get", side_effect=problem), self.assertRaises(live.Unavailable):
                live.fetch(["eid-sale"], D1, D2)
        with mock.patch("core.live.get", return_value="<html>not json</html>"), self.assertRaises(live.Unavailable):
            live.fetch(["eid-sale"], D1, D2)

    def test_without_a_key_it_is_switched_off(self):
        with self.settings(LINKS_INTERNAL_KEY=""), mock.patch("core.live.get") as get:
            self.assertFalse(live.configured())
            with self.assertRaises(live.Unavailable):
                live.fetch(["eid-sale"], D1, D2)
        get.assert_not_called()

    def test_a_pasted_address_becomes_the_short_name(self):
        for typed, slug in (
            ("eid-sale", "eid-sale"), ("  Eid-Sale ", "eid-sale"), ("https://links.marketian.net/Eid-Sale", "eid-sale"),
            ("links.marketian.net/eid-sale/", "eid-sale"), ("https://links.marketian.net/eid-sale?utm_source=x", "eid-sale"),
            ("", ""), ("https://links.marketian.net/", ""),
        ):
            self.assertEqual(live.clean_slug(typed), slug, typed)
        self.assertEqual(live.public_address("eid-sale"), "https://links.marketian.net/eid-sale")
