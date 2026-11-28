"""The Content column: what an ad shows (its headlines and descriptions), from an ad-level file."""

import io

from django.test import TestCase

from core.importers.csv_import import parse, save
from core.models import DataSource, MatchRule, MetricRow
from core.tables import build_table

from . import factories as make
from .test_csv_import import D19, D20

ADS_HEAD = (
    "Day,Campaign,Campaign ID,Ad group,Ad group ID,Ad ID,Ad type,Headline 1,Headline 1 position,Headline 2,Headline 3,"
    "Description 1,Description 2,Final URL,Currency code,Impr.,Clicks,Cost\n"
)
FAN_AD = "2026-11-19,SSG Fan Sale,11,Ceiling fans,21,31,Responsive search ad,Quiet ceiling fans,1,5 year warranty, -- ,Order online today,Free delivery in Dhaka,https://example.com/fans,BDT,1000,40,123.40\n"
SAME_AD_NEXT_DAY = FAN_AD.replace("2026-11-19", "2026-11-20").replace("1000,40,123.40", "500,10,30")


def read(lines, head=ADS_HEAD):
    return parse(io.BytesIO((head + lines).encode()), DataSource.GOOGLE)


class ContentFromFileTests(TestCase):
    def test_headlines_and_descriptions_become_the_content(self):
        parsed = read(FAN_AD)
        self.assertEqual(parsed.errors, [])
        self.assertEqual(
            parsed.rows[0]["content"],
            "Ad type: Responsive search ad\nHeadline: Quiet ceiling fans | 5 year warranty\nDescription: Order online today | Free delivery in Dhaka",
        )
        # Where a headline is pinned is not content, and the columns are still kept as they came.
        self.assertNotIn("position", parsed.rows[0]["content"])
        self.assertEqual(parsed.rows[0]["extra"]["Headline 1 position"], "1")

    def test_a_file_without_ad_text_has_no_content(self):
        head = "Day,Campaign,Campaign ID,Impr.,Clicks,Cost\n"
        self.assertEqual(read("2026-11-19,SSG Fan Sale,11,10,1,5\n", head).rows[0]["content"], "")

    def test_meta_ad_text(self):
        head = "Day,Campaign name,Ad name,Body (ad settings),Title (ad settings),Call to action (ad settings),Impressions,Link clicks,Amount spent (BDT)\n"
        line = "2026-11-19,Eid collection,Carousel Jamdani,Handloom Jamdani for Eid,Shop the collection,SHOP_NOW,900,30,450\n"
        row = parse(io.BytesIO((head + line).encode()), DataSource.META).rows[0]
        self.assertEqual(row["ad"], "Carousel Jamdani")
        self.assertEqual(row["content"], "Body (ad settings): Handloom Jamdani for Eid\nTitle (ad settings): Shop the collection\nCall to action (ad settings): SHOP_NOW")

    def test_bangla_text_and_a_very_long_text(self):
        line = FAN_AD.replace("Quiet ceiling fans", "নীরব সিলিং ফ্যান").replace("Order online today", "x" * 6000)
        content = read(line).rows[0]["content"]
        self.assertIn("নীরব সিলিং ফ্যান", content)
        self.assertLessEqual(len(content), 4000)


class ContentInReportsTests(TestCase):
    def setUp(self):
        self.service = make.service("Super Star Group")
        self.source = make.source()
        # Everything in this ad account belongs to the service.
        MatchRule.objects.create(service=self.service, method=MatchRule.ACCOUNT, source=self.source)
        save(self.source, read(FAN_AD + SAME_AD_NEXT_DAY))

    def test_the_content_is_stored_with_the_ad(self):
        self.assertEqual(MetricRow.objects.count(), 2)
        self.assertTrue(all(row.content.startswith("Ad type: Responsive search ad") for row in MetricRow.objects.all()))

    def test_a_report_that_shares_content_shows_it_once_per_ad(self):
        report = make.report(self.service, ["campaign", "content", "final_url", "impressions", "clicks"], level="ad")
        table = build_table(report, D19, D20)
        self.assertEqual([column.key for column in table.columns], ["campaign", "content", "final_url", "impressions", "clicks"])
        self.assertEqual(len(table.rows), 1)
        row = table.rows[0]
        self.assertIn("Headline: Quiet ceiling fans | 5 year warranty", row["content"])
        self.assertEqual((row["impressions"], row["clicks"]), (1500, 50))

    def test_a_report_that_does_not_share_content_has_none_of_it(self):
        report = make.report(self.service, ["campaign", "ad", "impressions"], level="ad")
        table = build_table(report, D19, D20)
        self.assertNotIn("content", [column.key for column in table.columns])
        self.assertFalse(any("content" in row for row in table.rows))
        self.assertNotIn("Quiet ceiling fans", repr(table))

    def test_content_is_not_a_column_of_a_campaign_report(self):
        report = make.report(self.service, ["campaign", "content", "impressions"], level="campaign")
        table = build_table(report, D19, D20)
        self.assertEqual([column.key for column in table.columns], ["campaign", "impressions"])

    def test_an_ad_whose_text_changed_shows_the_latest(self):
        save(self.source, read(SAME_AD_NEXT_DAY.replace("Quiet ceiling fans", "Silent ceiling fans")))
        report = make.report(self.service, ["content", "impressions"], level="ad")
        table = build_table(report, D19, D20)
        self.assertEqual(len(table.rows), 1)
        self.assertIn("Silent ceiling fans", table.rows[0]["content"])
        self.assertEqual(table.rows[0]["impressions"], 1500)
