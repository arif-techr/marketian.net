"""The Google Ads feed: the page that hands out the script, and the address the script posts to."""

import json
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import Client, TestCase
from django.utils import timezone

from core.importers import google_ads
from core.models import Campaign, DataSource, MatchRule, MetricRow, PlacementRow
from core.tests import factories

from .tests import ADMIN, Screens, two_hosts, url

INGEST = "/ingest/google-ads/"


def script_source(**changes):
    source = factories.source(account_id="700-115-0766", method=DataSource.SCRIPT, currency="USD", label="PixelBoost")
    for name, value in changes.items():
        setattr(source, name, value)
    key, source.token_hash = google_ads.new_key()
    source.save()
    return source, key


class FeedPageTests(Screens):
    def test_saving_a_script_source_leads_to_its_feed_page(self):
        response = self.post("source_add", {"platform": "google", "label": "PixelBoost", "account_id": "700-115-0766",
                                            "method": "script", "currency": "USD"})
        source = DataSource.objects.get()
        self.assertRedirects(response, url("source_feed", source_id=source.pk))
        page = self.get("source_feed", source_id=source.pk)
        self.assertContains(page, "Make the key and script")
        self.assertNotContains(page, "gads_")
        self.assertContains(self.get("sources"), "Set up automatic updates")

    def test_making_the_key_shows_the_script_once(self):
        source = factories.source(account_id="700-115-0766", method=DataSource.SCRIPT)
        made = self.post("source_feed", source_id=source.pk)
        self.assertEqual(made.status_code, 200)
        script = made.context["script"]
        key = script.split('"700-115-0766": "')[1].split('"')[0]
        self.assertTrue(key.startswith("gads_"))
        self.assertIn(f'var ENDPOINT = "http://{ADMIN}{INGEST}";', script)
        self.assertIn("no-store", made["Cache-Control"])

        source.refresh_from_db()
        self.assertEqual(source.token_hash, google_ads.hash_key(key))
        self.assertNotIn(key, source.token_hash)  # only the hash is kept
        self.assertEqual(google_ads.source_for(key), source)

        again = self.get("source_feed", source_id=source.pk)
        self.assertNotContains(again, key)
        self.assertContains(again, "This feed has a key")
        self.assertNotContains(self.get("source_edit", source_id=source.pk), key)

    def test_a_new_key_ends_the_old_one(self):
        source, old = script_source()
        self.post("source_feed", source_id=source.pk)
        self.assertIsNone(google_ads.source_for(old))

    def test_a_csv_or_meta_source_gets_no_key(self):
        source = factories.source(method=DataSource.UPLOAD)
        self.assertContains(self.get("source_feed", source_id=source.pk), "Automatic updates need")
        self.post("source_feed", source_id=source.pk)
        self.assertEqual(DataSource.objects.get(pk=source.pk).token_hash, "")

    def test_on_a_pc_the_page_says_google_cannot_reach_it(self):
        source = factories.source(method=DataSource.SCRIPT)
        with self.settings(ADMIN_HOSTS=["admin.localhost"], ALLOWED_HOSTS=["admin.localhost"]):
            page = Client(headers={"host": "admin.localhost"})
            page.force_login(self.staff)
            self.assertContains(page.get(url("source_feed", source_id=source.pk)), "can't reach a computer")
        self.assertNotContains(self.get("source_feed", source_id=source.pk), "can't reach a computer")


@two_hosts
class IngestTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(headers={"host": ADMIN})
        self.source, self.key = script_source()
        self.today = timezone.localdate()

    def body(self, **changes):
        day = self.today.isoformat()
        data = {
            "account_id": "700-115-0766", "currency": "USD", "days": [day],
            "rows": [
                {"day": day, "campaign_id": "11", "campaign": "PB | Search | Fans", "ad_group_id": "21", "ad_group": "Ceiling fans",
                 "ad_id": "31", "ad": "RESPONSIVE_SEARCH_AD 31", "final_url": "https://example.com/fans",
                 "content": "Headline: Quiet fans | 5 year warranty\nDescription: Order today",
                 "impressions": 1000, "clicks": "40", "cost_micros": 12340000, "conversions": 2.5},
                {"day": day, "campaign_id": "12", "campaign": "PB | Performance Max", "impressions": 500, "clicks": 5, "cost_micros": 1500000},
            ],
            "placements": [{"day": day, "campaign_id": "11", "campaign": "PB | Search | Fans", "placement": "youtube.com",
                            "impressions": 300, "clicks": 3, "cost_micros": 900000}],
        }
        return data | changes

    def send(self, data=None, key=None, **kwargs):
        headers = {"Authorization": f"Bearer {self.key if key is None else key}"}
        payload = json.dumps(self.body() if data is None else data) if not isinstance(data, (str, bytes)) else data
        return self.client.post(INGEST, payload, content_type="application/json", headers=headers, **kwargs)

    def test_a_post_stores_rows_campaigns_and_placements(self):
        response = self.send()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "rows": 2, "placements": 1, "history_through": None})
        row = MetricRow.objects.get(ad_id="31")
        self.assertEqual((row.campaign.name, row.ad_group_name, row.final_url, row.impressions, row.clicks, row.cost, row.conversions, row.currency),
                         ("PB | Search | Fans", "Ceiling fans", "https://example.com/fans", 1000, 40, Decimal("12.3400"), Decimal("2.5000"), "USD"))
        self.assertEqual(row.content, "Headline: Quiet fans | 5 year warranty\nDescription: Order today")
        self.assertEqual(MetricRow.objects.get(ad_id="").content, "")  # a campaign without ordinary ads has no ad text
        self.assertEqual(PlacementRow.objects.get().cost, Decimal("0.9000"))
        self.assertEqual(Campaign.objects.filter(source=self.source).count(), 2)
        self.source.refresh_from_db()
        self.assertIsNotNone(self.source.last_sync_at)
        self.assertEqual(self.source.last_error, "")

    def test_the_same_post_twice_changes_nothing(self):
        self.send()
        self.send()
        self.assertEqual((MetricRow.objects.count(), PlacementRow.objects.count(), Campaign.objects.count()), (2, 1, 2))
        self.assertEqual(sum(row.impressions for row in MetricRow.objects.all()), 1500)

    def test_numbers_google_took_back_are_replaced_and_an_empty_day_is_cleared(self):
        self.send()
        revised = self.body()
        revised["rows"][0]["impressions"] = 900
        revised["rows"].pop()
        self.send(revised)
        self.assertEqual([row.impressions for row in MetricRow.objects.all()], [900])

        self.send(self.body(rows=[], placements=[]))
        self.assertEqual((MetricRow.objects.count(), PlacementRow.objects.count()), (0, 0))
        # Another day's rows are left alone.
        earlier = (self.today - timedelta(days=1)).isoformat()
        self.send(self.body(days=[earlier], placements=[], rows=[{"day": earlier, "campaign_id": "11", "campaign": "PB", "impressions": 7}]))
        self.send(self.body(rows=[], placements=[]))
        self.assertEqual([row.impressions for row in MetricRow.objects.all()], [7])

    def test_history_posts_move_the_mark_back_and_every_answer_says_where_it_stands(self):
        week = [(self.today - timedelta(days=back)).isoformat() for back in range(20, 13, -1)]
        rows = [{"day": week[2], "campaign_id": "11", "campaign": "PB | Search | Fans", "impressions": 70, "clicks": 2, "cost_micros": 500000}]
        answer = self.send(self.body(history=True, days=week, rows=rows, placements=[])).json()
        self.assertEqual(answer["history_through"], week[0])
        self.assertEqual(MetricRow.objects.get().impressions, 70)

        # An older week without any numbers still moves the mark: the script must not ask for it again.
        older = [(self.today - timedelta(days=back)).isoformat() for back in range(27, 20, -1)]
        self.assertEqual(self.send(self.body(history=True, days=older, rows=[], placements=[])).json()["history_through"], older[0])
        # A newer week, or a post that isn't history, leaves it where it is.
        self.assertEqual(self.send(self.body(history=True, days=week, rows=rows, placements=[])).json()["history_through"], older[0])
        self.assertEqual(self.send().json()["history_through"], older[0])
        self.assertEqual(self.send(self.body(history="yes", days=[(self.today - timedelta(days=90)).isoformat()], rows=[], placements=[])).json()["history_through"], older[0])
        self.source.refresh_from_db()
        self.assertEqual(self.source.history_through.isoformat(), older[0])
        # The week of history and today's rows are both there, counted once.
        self.assertEqual(sum(row.impressions for row in MetricRow.objects.all()), 70 + 1500)

    def test_new_campaigns_are_assigned_by_the_rules(self):
        service = factories.service("PixelBoost")
        MatchRule.objects.create(service=service, method=MatchRule.NAME, field=MatchRule.CAMPAIGN, comparison=MatchRule.STARTS_WITH, text="pb | search")
        self.send()
        self.assertEqual(Campaign.objects.get(external_id="11").service, service)
        self.assertIsNone(Campaign.objects.get(external_id="12").service)

    def test_a_wrong_or_missing_key_gets_401_and_no_detail(self):
        other, other_key = factories.source(account_id="1", method=DataSource.UPLOAD, label="CSV"), google_ads.new_key()[0]
        other.token_hash = google_ads.hash_key(other_key)  # a key on a source that isn't a script feed opens nothing
        other.save()
        for key in ("", "gads_wrong", "x" * 500, other_key, self.source.token_hash):
            response = self.send(key=key)
            self.assertEqual(response.status_code, 401, key[:12])
            self.assertEqual(response.json(), {"ok": False})
        self.assertEqual(self.client.post(INGEST, "{}", content_type="application/json").status_code, 401)
        self.assertEqual(self.client.post(INGEST, "{}", content_type="application/json", headers={"Authorization": f"Basic {self.key}"}).status_code, 401)
        self.assertFalse(MetricRow.objects.exists())

    def test_it_only_takes_posts_and_gives_no_data_back(self):
        self.send()
        for response in (self.client.get(INGEST), self.client.get(INGEST, headers={"Authorization": f"Bearer {self.key}"})):
            self.assertEqual(response.status_code, 405)
        self.assertNotIn("PB |", self.send().content.decode())

    def test_the_key_of_one_account_does_not_take_another_accounts_numbers(self):
        response = self.send(self.body(account_id="999-999-9999"))
        self.assertEqual(response.status_code, 400)
        self.assertIn("belongs to Google Ads account 700-115-0766", response.json()["error"])
        self.assertFalse(MetricRow.objects.exists())
        self.source.refresh_from_db()
        self.assertIn("belongs to", self.source.last_error)
        self.assertEqual(self.send(self.body(account_id="7001150766")).status_code, 200)  # with or without dashes

    def test_a_bad_row_refuses_the_whole_post(self):
        good = self.body()["rows"][0]
        for change, said in (
            ({"day": "27/11/2026"}, "Row 1: the day"),
            ({"day": (self.today + timedelta(days=5)).isoformat()}, "in the future"),
            ({"impressions": -1}, "impressions"),
            ({"clicks": 1.5}, "clicks"),
            ({"clicks": True}, "clicks"),
            ({"cost_micros": "12.5"}, "cost_micros"),
            ({"conversions": "NaN"}, "conversions"),
            ({"campaign_id": "", "campaign": ""}, "no campaign"),
        ):
            response = self.send(self.body(rows=[good | change]))
            self.assertEqual(response.status_code, 400, change)
            self.assertIn(said, response.json()["error"], change)
        for data in ("not json", "[1, 2]", json.dumps(self.body(rows="x")), json.dumps(self.body(currency="taka")),
                     json.dumps(self.body(placements=[{"day": self.today.isoformat(), "campaign": "PB"}]))):
            self.assertEqual(self.send(data).status_code, 400, data[:30])
        self.assertFalse(MetricRow.objects.exists())
        self.assertFalse(Campaign.objects.exists())

    def test_too_large_or_too_many(self):
        with self.settings(DATA_UPLOAD_MAX_MEMORY_SIZE=2000):
            self.assertEqual(self.send(self.body(rows=[self.body()["rows"][1]] * 40)).status_code, 413)
        day = self.today.isoformat()
        many = [{"day": day, "campaign_id": "1", "campaign": "PB", "ad_id": str(n)} for n in range(google_ads.MAX_ROWS + 1)]
        self.assertEqual(self.send(self.body(rows=many, placements=[])).status_code, 400)
        self.assertFalse(MetricRow.objects.exists())

    def test_more_than_60_posts_in_an_hour_are_turned_away(self):
        empty = self.body(rows=[], placements=[])
        for _ in range(60):
            self.assertEqual(self.send(empty).status_code, 200)
        self.assertEqual(self.send(empty).status_code, 429)
        # Wrong keys are not counted against the feed.
        cache.clear()
        for _ in range(70):
            self.send(key="gads_wrong")
        self.assertEqual(self.send(empty).status_code, 200)

    def test_an_upload_of_a_day_the_feed_owns_is_refused(self):
        from core.importers import csv_import

        self.send()
        upload = factories.source(account_id="700-115-0766", method=DataSource.UPLOAD, label="PixelBoost CSV")
        rows = [dict(self.body()["rows"][1], day=self.today, cost=Decimal("1"), currency="USD", ad_group_id="", ad_group="",
                     ad_id="", ad="", final_url="", conversions=Decimal("0"), extra={})]
        with self.assertRaises(csv_import.Refused):
            csv_import.save(upload, google_ads.as_parsed(rows))


PLUGIN_CSV = (
    "Day,Campaign,Campaign ID,Ad group,Ad group ID,Ad ID,Headline 1,Final URL,Currency code,Impr.,Clicks,Cost\n"
    "2026-11-19,SSG Fan Sale,11,Ceiling fans,21,31,Quiet fans,https://example.com/fans,BDT,1000,40,123.40\n"
    "2026-11-20,SSG Fan Sale,11,Ceiling fans,21,31,Quiet fans,https://example.com/fans,BDT,500,10,30\n"
)


class PluginPageTests(Screens):
    def test_a_plugin_source_gets_a_key_shown_once(self):
        response = self.post("source_add", {"platform": "google", "label": "SSG by plugin", "account_id": "345-538-3568",
                                            "method": "plugin", "currency": "BDT"})
        source = DataSource.objects.get()
        self.assertRedirects(response, url("source_feed", source_id=source.pk))
        self.assertContains(self.get("source_feed", source_id=source.pk), "Make the key")
        made = self.post("source_feed", source_id=source.pk)
        key = made.context["new_key"]
        self.assertContains(made, key)
        self.assertContains(made, "/ingest/csv/")
        self.assertEqual(google_ads.feed_source_for(key), DataSource.objects.get())
        self.assertIsNone(google_ads.source_for(key))  # not a script feed's key
        self.assertNotContains(self.get("source_feed", source_id=source.pk), key)
        self.assertContains(self.get("sources"), "Plugin key")

    def test_the_extension_can_be_downloaded_from_the_plugin_page(self):
        import io
        import json
        import zipfile

        source = factories.source(method=DataSource.PLUGIN)
        self.assertContains(self.get("source_feed", source_id=source.pk), url("extension_download"))
        response = self.get("extension_download")
        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertIn("marketian-ads-sender.zip", response["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = sorted(archive.namelist())
            manifest = json.loads(archive.read("marketian-ads-sender/manifest.json"))
        self.assertEqual(names, sorted(f"marketian-ads-sender/{name}" for name in ("manifest.json", "popup.html", "popup.js", "lib.js", "reader.js", "README.md")))
        self.assertEqual(manifest["manifest_version"], 3)

    def test_meta_may_use_the_plugin_too(self):
        self.post("source_add", {"platform": "meta", "label": "SSG Meta", "account_id": "act_1", "method": "plugin", "currency": "BDT"})
        self.assertEqual(DataSource.objects.get().method, "plugin")


@two_hosts
class CsvIngestTests(TestCase):
    URL = "/ingest/csv/"

    def setUp(self):
        cache.clear()
        self.client = Client(headers={"host": ADMIN})
        self.source = factories.source(account_id="345-538-3568", method=DataSource.PLUGIN, label="SSG by plugin")
        self.key, self.source.token_hash = google_ads.new_key()
        self.source.save()

    def send(self, text=PLUGIN_CSV, key=None):
        headers = {"Authorization": f"Bearer {self.key if key is None else key}"}
        return self.client.post(self.URL, text.encode("utf-8"), content_type="text/csv", headers=headers)

    def test_a_report_is_stored_like_an_uploaded_file(self):
        response = self.send()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "rows": 2, "left_out": 0, "errors": [], "day_from": "2026-11-19", "day_to": "2026-11-20"})
        self.assertEqual(sum(row.impressions for row in MetricRow.objects.all()), 1500)
        self.assertIn("Headline: Quiet fans", MetricRow.objects.first().content)
        self.source.refresh_from_db()
        self.assertIsNotNone(self.source.last_sync_at)

    def test_the_same_report_twice_changes_nothing(self):
        self.send()
        self.send()
        self.assertEqual((MetricRow.objects.count(), Campaign.objects.count()), (2, 1))

    def test_rows_that_cannot_be_read_are_said_and_the_rest_is_kept(self):
        text = PLUGIN_CSV + "not a day,SSG Fan Sale,11,Ceiling fans,21,31,Quiet fans,,BDT,1,1,1\n"
        data = self.send(text).json()
        self.assertEqual((data["rows"], data["left_out"]), (2, 1))
        self.assertIn("Row", data["errors"][0])

    def test_a_file_that_is_no_report_is_refused_and_remembered(self):
        for text in ("hello", "Campaign,Impr.\nSSG,10\n", ""):
            response = self.send(text)
            self.assertEqual(response.status_code, 400, text)
            self.assertFalse(response.json()["ok"])
        self.assertFalse(MetricRow.objects.exists())
        self.source.refresh_from_db()
        self.assertTrue(self.source.last_error)

    def test_a_failed_post_leaves_the_earlier_numbers(self):
        self.send()
        self.send("Campaign,Impr.\nSSG,10\n")
        self.assertEqual(sum(row.impressions for row in MetricRow.objects.all()), 1500)

    def test_only_a_plugin_sources_key_opens_it(self):
        script, script_key = script_source()
        for key in ("", "gads_wrong", script_key, self.source.token_hash):
            self.assertEqual(self.send(key=key).status_code, 401, key[:10])
        self.assertEqual(self.client.post(self.URL, b"x", content_type="text/csv").status_code, 401)
        self.assertEqual(self.client.get(self.URL, headers={"Authorization": f"Bearer {self.key}"}).status_code, 405)
        self.assertFalse(MetricRow.objects.exists())

    def test_too_large(self):
        with self.settings(DATA_UPLOAD_MAX_MEMORY_SIZE=100):
            self.assertEqual(self.send().status_code, 413)
