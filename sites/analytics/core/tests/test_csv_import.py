import io
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import Sum
from django.test import TestCase

from core.importers import csv_import
from core.importers.csv_import import Refused, parse, save
from core.models import Campaign, DataSource, MatchRule, MetricRow, PlacementRow

from . import factories as make

SAMPLES = Path(__file__).parent / "samples"
D19, D20, D21 = date(2026, 11, 19), date(2026, 11, 20), date(2026, 11, 21)

GOOGLE_HEAD = "Day,Campaign,Campaign ID,Ad group,Ad group ID,Ad ID,Final URL,Currency code,Impr.,Clicks,Cost,Conversions\n"


def sample(name):
    return io.BytesIO((SAMPLES / name).read_bytes())


def google(lines, head=GOOGLE_HEAD):
    """A Google Ads file with the usual headings and these data lines."""
    return parse(io.BytesIO((head + lines).encode()), DataSource.GOOGLE)


def meta(text):
    return parse(io.BytesIO(text.encode()), DataSource.META)


def totals(model=MetricRow, **where):
    found = model.objects.filter(**where).aggregate(impressions=Sum("impressions"), clicks=Sum("clicks"), cost=Sum("cost"))
    return found["impressions"], found["clicks"], found["cost"]


class GoogleSampleTests(TestCase):
    def setUp(self):
        self.source = make.source(currency="")
        self.parsed = parse(sample("google_ads.csv"), DataSource.GOOGLE)

    def test_it_is_read_without_errors(self):
        self.assertEqual(self.parsed.errors, [])
        self.assertEqual(len(self.parsed.rows), 4)
        self.assertEqual((self.parsed.day_from, self.parsed.day_to), (D19, D20))

    def test_the_first_row(self):
        row = self.parsed.rows[0]
        self.assertEqual(row["day"], D19)
        self.assertEqual((row["campaign_id"], row["campaign"]), ("1001", "SSG Fan Sale"))
        self.assertEqual((row["ad_group_id"], row["ad_group"], row["ad_id"]), ("2001", "Ceiling fans", "3001"))
        self.assertEqual(row["final_url"], "https://superstar.example/fans")
        # "1,234" is one thousand two hundred and thirty-four, not 1.
        self.assertEqual((row["impressions"], row["clicks"]), (1234, 56))
        self.assertEqual((row["cost"], row["conversions"]), (Decimal("2345.50"), Decimal("3")))
        self.assertEqual(row["currency"], "BDT")
        self.assertNotIn("placement", row)
        # A column we have no field for is kept as it came.
        self.assertEqual(row["extra"], {"Avg. CPC": "41.88"})

    def test_it_is_saved(self):
        self.assertEqual(save(self.source, self.parsed), 4)
        self.assertEqual(Campaign.objects.count(), 2)
        self.assertEqual(MetricRow.objects.count(), 4)
        # The file's own "Total" line says the same, and was not imported as a row.
        self.assertEqual(totals(), (2634, 106, Decimal("4545.50")))
        self.assertEqual(MetricRow.objects.aggregate(Sum("conversions"))["conversions__sum"], Decimal("6.5"))
        self.assertEqual(PlacementRow.objects.count(), 0)
        self.assertEqual(set(MetricRow.objects.values_list("currency", flat=True)), {"BDT"})

        fan = Campaign.objects.get(external_id="1001")
        self.assertEqual((fan.name, fan.source), ("SSG Fan Sale", self.source))
        self.assertEqual(fan.rows.count(), 3)
        row = fan.rows.get(day=D20, ad_id="3002")
        self.assertEqual((row.ad_group_id, row.ad_group_name, row.final_url), ("2002", "Table fans", "https://superstar.example/table-fans"))
        self.assertEqual((row.impressions, row.clicks, row.cost), (300, 0, Decimal("0")))

    def test_bangla_names_arrive_whole(self):
        save(self.source, self.parsed)
        self.assertEqual(Campaign.objects.get(external_id="1002").name, "সুপার স্টার লাইট অফার")

    def test_the_source_learns_its_currency_and_when_it_was_updated(self):
        self.assertIsNone(self.source.last_sync_at)
        save(self.source, self.parsed)
        self.source.refresh_from_db()
        self.assertEqual(self.source.currency, "BDT")
        self.assertIsNotNone(self.source.last_sync_at)

    def test_importing_the_same_file_again_changes_nothing(self):
        save(self.source, self.parsed)
        before = (Campaign.objects.count(), MetricRow.objects.count(), totals())
        self.assertEqual(save(self.source, parse(sample("google_ads.csv"), DataSource.GOOGLE)), 4)
        self.assertEqual(save(self.source, self.parsed), 4)
        self.assertEqual((Campaign.objects.count(), MetricRow.objects.count(), totals()), before)
        self.assertEqual(before, (2, 4, (2634, 106, Decimal("4545.50"))))

    def test_it_can_be_an_uploaded_file_or_plain_text(self):
        data = (SAMPLES / "google_ads.csv").read_bytes()
        self.assertEqual(len(parse(SimpleUploadedFile("report.csv", data), DataSource.GOOGLE).rows), 4)
        self.assertEqual(len(parse(io.StringIO(data.decode()), DataSource.GOOGLE).rows), 4)


class MetaSampleTests(TestCase):
    def setUp(self):
        self.source = make.source(platform=DataSource.META, account_id="act_77", currency="")
        self.parsed = parse(sample("meta_ads.csv"), DataSource.META)

    def test_it_is_read_without_errors(self):
        self.assertEqual(self.parsed.errors, [])
        self.assertEqual(len(self.parsed.rows), 3)
        self.assertEqual((self.parsed.day_from, self.parsed.day_to), (D19, D20))

    def test_meta_s_own_headings_are_understood(self):
        row = self.parsed.rows[0]
        self.assertEqual(row["day"], D19)
        self.assertEqual((row["campaign_id"], row["campaign"]), ("120001", "SSG Reels"))
        self.assertEqual((row["ad_group_id"], row["ad_group"]), ("130001", "Dhaka 18-35"))  # the ad set
        self.assertEqual((row["ad_id"], row["ad"]), ("140001", "Reel fan 15s"))
        self.assertEqual(row["final_url"], "https://superstar.example/fans")
        # Link clicks, not "Clicks (all)", which is kept with the other extra columns.
        self.assertEqual((row["impressions"], row["clicks"]), (5000, 120))
        self.assertEqual((row["cost"], row["conversions"]), (Decimal("1500.75"), Decimal("12")))
        self.assertEqual(row["extra"], {"Clicks (all)": "180", "Frequency": "1.20"})

    def test_the_currency_comes_from_the_amount_spent_heading(self):
        self.assertEqual({row["currency"] for row in self.parsed.rows}, {"BDT"})
        dollars = meta("Day,Campaign name,Impressions,Amount spent (USD)\n2026-11-19,Export,100,12.50\n")
        self.assertEqual(dollars.errors, [])
        self.assertEqual((dollars.rows[0]["currency"], dollars.rows[0]["cost"]), ("USD", Decimal("12.50")))

    def test_an_empty_cell_is_zero(self):
        row = self.parsed.rows[2]
        self.assertEqual((row["ad"], row["clicks"], row["conversions"]), ("ছবি বিজ্ঞাপন", 0, Decimal("0")))

    def test_it_is_saved(self):
        self.assertEqual(save(self.source, self.parsed), 3)
        self.assertEqual(Campaign.objects.count(), 1)
        self.assertEqual(totals(), (10000, 220, Decimal("3001.00")))
        self.assertEqual(MetricRow.objects.get(ad_id="140002").ad_name, "ছবি বিজ্ঞাপন")
        self.source.refresh_from_db()
        self.assertEqual(self.source.currency, "BDT")
        self.assertEqual(save(self.source, self.parsed), 3)
        self.assertEqual((MetricRow.objects.count(), totals()), (3, (10000, 220, Decimal("3001.00"))))

    def test_day_wins_over_reporting_starts_and_link_is_the_url(self):
        parsed = meta("Reporting starts,Day,Campaign name,Link,Clicks (all)\n2026-11-01,2026-11-19,SSG,https://x.example/,7\n")
        self.assertEqual(parsed.errors, [])
        row = parsed.rows[0]
        self.assertEqual((row["day"], row["final_url"], row["clicks"]), (D19, "https://x.example/", 7))

    def test_a_line_that_covers_more_than_one_day_is_refused(self):
        parsed = meta(
            "Reporting starts,Reporting ends,Campaign name,Impressions\n"
            "2026-11-01,2026-11-30,SSG month,9000\n"
            "2026-11-19,2026-11-19,SSG day,100\n"
        )
        self.assertEqual(len(parsed.errors), 1)
        self.assertIn("Row 2", parsed.errors[0])
        self.assertIn("more than one day", parsed.errors[0])
        self.assertEqual([row["campaign"] for row in parsed.rows], ["SSG day"])


class AwkwardFileTests(TestCase):
    """Review focus 5: imported correctly or refused with a clear message, never a crash or silent zeros."""

    def test_a_thousands_separator(self):
        parsed = google('2026-11-19,SSG,1,G,2,3,,BDT,"1,234,567","1,234","12,345.67","1,000.5"\n')
        self.assertEqual(parsed.errors, [])
        row = parsed.rows[0]
        self.assertEqual((row["impressions"], row["clicks"]), (1234567, 1234))
        self.assertEqual((row["cost"], row["conversions"]), (Decimal("12345.67"), Decimal("1000.5")))

    def test_two_dashes_mean_empty(self):
        parsed = google("2026-11-19,SSG,1,G,2,3, --,BDT,100, --,--,\n")
        self.assertEqual(parsed.errors, [])
        row = parsed.rows[0]
        self.assertEqual((row["impressions"], row["clicks"], row["cost"], row["conversions"]), (100, 0, Decimal("0"), Decimal("0")))
        self.assertEqual(row["final_url"], "")

    def test_totals_lines_are_left_out_wherever_the_word_total_is(self):
        parsed = google(
            "2026-11-19,SSG,1,G,2,3,,BDT,100,5,10.00,0\n"
            "Total: Campaigns, --, --, --, --, --, --,BDT,100,5,10.00,0\n"
            "Total: Account, --, --, --, --, --, --,BDT,100,5,10.00,0\n"
        )
        self.assertEqual((parsed.errors, len(parsed.rows)), ([], 1))
        # Campaign in the first column, the day somewhere else.
        parsed = parse(io.BytesIO(b"Campaign,Day,Impr.\nSSG,2026-11-19,100\nTotal: Account, --,100\n"), DataSource.GOOGLE)
        self.assertEqual((parsed.errors, len(parsed.rows)), ([], 1))
        # Meta's summary line: no day and no campaign.
        parsed = meta("Reporting starts,Reporting ends,Campaign name,Impressions\n,,,900\n2026-11-19,2026-11-19,SSG,900\n")
        self.assertEqual((parsed.errors, len(parsed.rows)), ([], 1))

    def test_a_campaign_called_total_something_is_still_a_campaign(self):
        parsed = parse(io.BytesIO(b"Campaign,Day,Impr.\nTotal Fitness,2026-11-19,100\nTotal Fitness,soon,100\n"), DataSource.GOOGLE)
        self.assertEqual([row["campaign"] for row in parsed.rows], ["Total Fitness"])
        self.assertEqual(len(parsed.errors), 1)  # the bad date is reported, not swallowed as a "total"
        self.assertIn("Row 3", parsed.errors[0])

    def test_a_byte_order_mark(self):
        parsed = parse(io.BytesIO(b"\xef\xbb\xbf" + (GOOGLE_HEAD + "2026-11-19,SSG,1,G,2,3,,BDT,100,5,10,0\n").encode()), DataSource.GOOGLE)
        self.assertEqual((parsed.errors, len(parsed.rows)), ([], 1))
        self.assertEqual(parsed.rows[0]["day"], D19)

    def test_invisible_characters_in_text_and_numbers(self):
        mark, hard_space = chr(0xFEFF), chr(0xA0)
        parsed = parse(io.StringIO(f"{mark}Day,Campaign,Impr.,Cost\n2026-11-19,{hard_space}SSG ,1{hard_space}234,10\n"), DataSource.GOOGLE)
        self.assertEqual(parsed.errors, [])
        self.assertEqual((parsed.rows[0]["campaign"], parsed.rows[0]["impressions"]), ("SSG", 1234))

    def test_the_excel_kind_of_csv_google_ads_offers(self):
        # "Excel .csv" in Google Ads: UTF-16 with tabs.
        text = (GOOGLE_HEAD + "2026-11-19,সুপার স্টার,1,G,2,3,,BDT,100,5,10,0\n").replace(",", "\t")
        parsed = parse(io.BytesIO(text.encode("utf-16")), DataSource.GOOGLE)
        self.assertEqual((parsed.errors, len(parsed.rows)), ([], 1))
        self.assertEqual(parsed.rows[0]["campaign"], "সুপার স্টার")

    def test_semicolons_between_the_columns(self):
        parsed = parse(io.BytesIO(b"Day;Campaign;Impr.;Cost\n2026-11-19;SSG;100;10.50\n"), DataSource.GOOGLE)
        self.assertEqual((parsed.errors, len(parsed.rows)), ([], 1))
        self.assertEqual(parsed.rows[0]["cost"], Decimal("10.50"))

    def test_bangla_text_in_names(self):
        parsed = google("2026-11-19,ঈদ অফার — ফ্যান,1,ঢাকা,2,3,,BDT,100,5,10,0\n")
        self.assertEqual(parsed.errors, [])
        self.assertEqual((parsed.rows[0]["campaign"], parsed.rows[0]["ad_group"]), ("ঈদ অফার — ফ্যান", "ঢাকা"))

    def test_headings_in_other_letter_case_and_with_spaces_around(self):
        parsed = parse(io.BytesIO(b" day , CAMPAIGN ,impr. , clicks\n2026-11-19,SSG,100,5\n"), DataSource.GOOGLE)
        self.assertEqual((parsed.errors, len(parsed.rows)), ([], 1))
        self.assertEqual((parsed.rows[0]["impressions"], parsed.rows[0]["clicks"]), (100, 5))

    def test_a_file_with_none_of_our_headings_is_refused(self):
        parsed = parse(io.BytesIO(b"Name,Amount,When\nSSG,100,2026-11-19\n"), DataSource.GOOGLE)
        self.assertEqual(parsed.rows, [])
        self.assertEqual(len(parsed.errors), 1)
        self.assertIn("headings", parsed.errors[0])
        self.assertIn("Impr.", parsed.errors[0])

    def test_a_meta_file_given_as_google_ads_is_refused_not_misread(self):
        parsed = parse(sample("meta_ads.csv"), DataSource.GOOGLE)
        self.assertEqual(parsed.rows, [])
        self.assertTrue(parsed.errors)

    def test_no_campaign_column(self):
        parsed = parse(io.BytesIO(b"Day,Impr.,Clicks\n2026-11-19,100,5\n"), DataSource.GOOGLE)
        self.assertEqual(parsed.rows, [])
        self.assertIn("campaign", parsed.errors[0].lower())

    def test_no_numbers_at_all(self):
        parsed = parse(io.BytesIO(b"Day,Campaign,Campaign ID\n2026-11-19,SSG,1\n"), DataSource.GOOGLE)
        self.assertEqual(parsed.rows, [])
        self.assertIn("Impr.", parsed.errors[0])

    def test_no_day_column(self):
        parsed = parse(io.BytesIO(b"Campaign,Campaign ID,Impr.,Clicks,Cost\nSSG,1,3000,90,500\n"), DataSource.GOOGLE)
        self.assertEqual(parsed.rows, [])
        self.assertEqual((parsed.day_from, parsed.day_to), (None, None))
        self.assertEqual(len(parsed.errors), 1)
        self.assertIn("no day column", parsed.errors[0])
        parsed = meta("Campaign name,Impressions,Amount spent (BDT)\nSSG,3000,500\n")
        self.assertEqual(parsed.rows, [])
        self.assertIn("no day column", parsed.errors[0])

    def test_a_number_that_cannot_be_read_names_its_row_and_is_not_a_zero(self):
        parsed = google(
            "2026-11-19,SSG,1,G,2,3,,BDT,100,5,10.00,0\n"
            "2026-11-20,SSG,1,G,2,3,,BDT,lots,5,10.00,0\n"
            '2026-11-21,SSG,1,G,2,3,,BDT,100,5,"1.234,56",0\n'
            "2026-11-22,SSG,1,G,2,3,,BDT,100,-5,10.00,0\n"
            "2026-11-23,SSG,1,G,2,3,,BDT,100,5.5,10.00,0\n"
        )
        self.assertEqual([row["day"] for row in parsed.rows], [D19])
        self.assertEqual(len(parsed.errors), 4)
        for error, (number, text, column) in zip(parsed.errors, [(3, "lots", "Impr."), (4, "1.234,56", "Cost"), (5, "-5", "Clicks"), (6, "5.5", "Clicks")]):
            self.assertIn(f"Row {number}", error)
            self.assertIn(text, error)
            self.assertIn(column, error)

    def test_a_date_that_cannot_be_read_names_its_row(self):
        parsed = google(
            "19/11/2026,SSG,1,G,2,3,,BDT,100,5,10,0\n"
            "2026-11-31,SSG,1,G,2,3,,BDT,100,5,10,0\n"
            '"Nov 19, 2026",SSG,1,G,2,3,,BDT,100,5,10,0\n'
            "19 November 2026,SSG,1,G,2,4,,BDT,100,5,10,0\n"
        )
        self.assertEqual([row["day"] for row in parsed.rows], [D19, D19])
        self.assertEqual(len(parsed.errors), 2)
        self.assertIn("Row 2", parsed.errors[0])
        self.assertIn("19/11/2026", parsed.errors[0])
        self.assertIn("Row 3", parsed.errors[1])

    def test_a_row_without_a_campaign_names_its_row(self):
        parsed = google("2026-11-19,,,G,2,3,,BDT,100,5,10,0\n")
        self.assertEqual(parsed.rows, [])
        self.assertIn("Row 2", parsed.errors[0])

    def test_row_numbers_count_the_lines_above_the_headings(self):
        parsed = parse(io.BytesIO(b"Ad report\nAll time\n" + (GOOGLE_HEAD + "soon,SSG,1,G,2,3,,BDT,1,1,1,1\n").encode()), DataSource.GOOGLE)
        self.assertIn("Row 4", parsed.errors[0])

    def test_an_empty_file_and_a_file_with_only_headings(self):
        self.assertTrue(parse(io.BytesIO(b""), DataSource.GOOGLE).errors)
        parsed = google("")
        self.assertEqual(parsed.rows, [])
        self.assertIn("no rows", parsed.errors[0])

    def test_a_file_that_is_not_text_is_refused(self):
        for junk in (b"PK\x03\x04\x14\x00\x06\x00\x08\x00\xff\xfe\xfd", b"Day,Campaign,Impr.\n2026-11-19,Caf\xe9,100\n"):
            parsed = parse(io.BytesIO(junk), DataSource.GOOGLE)
            self.assertEqual(parsed.rows, [])
            self.assertEqual(len(parsed.errors), 1)

    def test_a_great_many_bad_rows_give_a_short_list(self):
        parsed = google("".join(f"soon,SSG,1,G,2,{n},,BDT,1,1,1,1\n" for n in range(500)))
        self.assertLessEqual(len(parsed.errors), 60)
        self.assertIn("more", parsed.errors[-1])

    def test_lines_about_the_same_ad_and_day_are_added_together(self):
        # A file split by device or network has several lines per ad and day.
        parsed = google(
            "2026-11-19,SSG,1,G,2,3,,BDT,100,5,10.00,1\n"
            "2026-11-19,SSG,1,G,2,3,,BDT,50,2,4.50,0.5\n"
            "2026-11-19,SSG,1,G,2,9,,BDT,7,1,1,0\n"
        )
        self.assertEqual(len(parsed.rows), 2)
        row = parsed.rows[0]
        self.assertEqual((row["impressions"], row["clicks"], row["cost"], row["conversions"]), (150, 7, Decimal("14.50"), Decimal("1.5")))
        self.assertEqual(save(make.source(), parsed), 2)
        self.assertEqual(totals(), (157, 8, Decimal("15.50")))

    def test_a_file_without_ids_uses_the_names(self):
        source = make.source()
        text = "Day,Campaign,Ad group,Impr.\n2026-11-19,SSG Fan Sale,Ceiling,100\n2026-11-19,SSG Fan Sale,Table,50\n"
        save(source, parse(io.StringIO(text), DataSource.GOOGLE))
        save(source, parse(io.StringIO(text.replace("2026-11-19", "2026-11-20")), DataSource.GOOGLE))
        campaign = Campaign.objects.get()
        self.assertEqual((campaign.name, campaign.rows.count()), ("SSG Fan Sale", 4))
        self.assertEqual(set(campaign.rows.values_list("ad_group_id", "ad_group_name")), {("Ceiling", "Ceiling"), ("Table", "Table")})

    def test_a_file_without_ids_finds_the_campaign_an_earlier_file_named(self):
        source = make.source()
        save(source, google("2026-11-19,SSG Fan Sale,1001,G,2,3,,BDT,100,5,10,0\n"))
        save(source, parse(io.StringIO("Day,Campaign,Impr.\n2026-11-20,SSG Fan Sale,40\n"), DataSource.GOOGLE))
        self.assertEqual(Campaign.objects.get().external_id, "1001")
        self.assertEqual(totals()[0], 140)

    def test_very_long_names_are_cut_not_a_crash(self):
        long_name = "ফ্যান " * 300
        parsed = google(f"2026-11-19,{long_name},1,{long_name},,,,BDT,100,5,10,0\n")
        self.assertEqual(parsed.errors, [])
        save(make.source(), parsed)
        row = MetricRow.objects.get()
        self.assertLessEqual(len(row.campaign.name), 500)
        self.assertLessEqual(len(row.ad_group_id), 200)


class SaveTests(TestCase):
    def setUp(self):
        self.upload = make.source(method=DataSource.UPLOAD)
        self.script = make.source(method=DataSource.SCRIPT)

    def file(self, *days, impressions=100, campaign="SSG Fan Sale,1001"):
        return google("".join(f"{day},{campaign},G,2,3,,BDT,{impressions},5,10.00,0\n" for day in days))

    def test_only_the_days_in_the_file_are_replaced(self):
        save(self.upload, self.file("2026-11-19", "2026-11-20"))
        save(self.upload, self.file("2026-11-20", "2026-11-21", impressions=7))
        self.assertEqual(dict(MetricRow.objects.values_list("day", "impressions")), {D19: 100, D20: 7, D21: 7})

    def test_a_corrected_file_takes_the_place_of_the_old_one_for_its_days(self):
        save(self.upload, google("2026-11-19,SSG,1,G,2,3,,BDT,100,5,10,0\n2026-11-19,SSG,1,G,2,4,,BDT,900,5,10,0\n"))
        save(self.upload, google("2026-11-19,SSG,1,G,2,3,,BDT,120,5,10,0\n"))
        self.assertEqual(list(MetricRow.objects.values_list("ad_id", "impressions")), [("3", 120)])

    def test_days_an_automatic_source_already_has_are_refused(self):
        save(self.script, self.file("2026-11-19", "2026-11-20"))
        with self.assertRaises(Refused) as refusal:
            save(self.upload, self.file("2026-11-20", "2026-11-21", impressions=7))
        self.assertIn("20 Nov 2026", str(refusal.exception))
        self.assertNotIn("21 Nov 2026", str(refusal.exception))
        # Nothing of the refused file was kept.
        self.assertEqual(MetricRow.objects.filter(campaign__source=self.upload).count(), 0)
        self.assertEqual(Campaign.objects.filter(source=self.upload).count(), 0)
        self.assertEqual(totals(), (200, 10, Decimal("20.00")))

    def test_with_replace_the_file_takes_those_days_over(self):
        save(self.script, self.file("2026-11-19", "2026-11-20"))
        self.assertEqual(save(self.upload, self.file("2026-11-20", "2026-11-21", impressions=7), replace=True), 2)
        # One source per ad account and day: nothing is counted twice.
        self.assertEqual(dict(MetricRow.objects.values_list("day", "impressions")), {D19: 100, D20: 7, D21: 7})
        self.assertEqual(set(MetricRow.objects.filter(campaign__source=self.script).values_list("day", flat=True)), {D19})

    def test_days_the_automatic_source_does_not_have_are_fine(self):
        save(self.script, self.file("2026-11-19"))
        self.assertEqual(save(self.upload, self.file("2026-11-20")), 1)
        self.assertEqual(MetricRow.objects.count(), 2)

    def test_another_ad_account_s_automatic_source_is_no_obstacle(self):
        save(make.source(method=DataSource.SCRIPT, account_id="999-999-9999"), self.file("2026-11-19"))
        save(make.source(method=DataSource.API, platform=DataSource.META), self.file("2026-11-19"))
        self.assertEqual(save(self.upload, self.file("2026-11-19")), 1)
        self.assertEqual(MetricRow.objects.count(), 3)

    def test_when_the_automatic_source_brings_a_day_the_upload_s_copy_goes(self):
        save(self.upload, self.file("2026-11-19", "2026-11-20", impressions=7))
        self.assertEqual(save(self.script, self.file("2026-11-20", "2026-11-21")), 2)
        self.assertEqual(dict(MetricRow.objects.values_list("day", "impressions")), {D19: 7, D20: 100, D21: 100})

    def test_the_source_s_own_currency_fills_in_when_the_file_has_none(self):
        dollars = make.source(account_id="555", currency="USD")
        save(dollars, parse(io.StringIO("Day,Campaign,Cost\n2026-11-19,Export,12.50\n"), DataSource.GOOGLE))
        self.assertEqual(MetricRow.objects.get().currency, "USD")
        # A file that says otherwise is believed for its rows, and the source keeps its own.
        save(dollars, parse(io.StringIO("Day,Campaign,Cost,Currency code\n2026-11-20,Export,9,bdt\n"), DataSource.GOOGLE))
        self.assertEqual(MetricRow.objects.get(day=D20).currency, "BDT")
        dollars.refresh_from_db()
        self.assertEqual(dollars.currency, "USD")

    def test_campaigns_are_made_once_and_given_to_their_service_by_the_rules(self):
        service = make.service("Super Star Group")
        MatchRule.objects.create(service=service, method=MatchRule.NAME, text="ssg")
        save(self.upload, self.file("2026-11-19"))
        save(self.upload, self.file("2026-11-20"))
        campaign = Campaign.objects.get()
        self.assertEqual((campaign.service, campaign.assigned_by), (service, "name"))

    def test_a_rule_on_the_ad_group_sees_the_rows_just_imported(self):
        service = make.service("Super Star Group")
        MatchRule.objects.create(service=service, method=MatchRule.NAME, field=MatchRule.AD_GROUP, text="ceiling")
        save(self.upload, google("2026-11-19,Winter push,1,Ceiling fans,2,3,,BDT,100,5,10,0\n"))
        self.assertEqual(Campaign.objects.get().service, service)

    def test_a_campaign_that_matches_nothing_stays_unassigned(self):
        make.service("Super Star Group")
        save(self.upload, self.file("2026-11-19"))
        self.assertEqual((Campaign.objects.get().service, Campaign.objects.get().assigned_by), (None, ""))

    def test_a_renamed_campaign_keeps_its_rows_and_is_matched_again(self):
        ssg, acme = make.service("Super Star Group"), make.service("Acme Ltd")
        MatchRule.objects.create(service=ssg, method=MatchRule.NAME, text="SSG")
        MatchRule.objects.create(service=acme, method=MatchRule.NAME, text="Acme")
        save(self.upload, self.file("2026-11-19"))
        save(self.upload, self.file("2026-11-20", campaign="Acme Fan Sale,1001"))
        campaign = Campaign.objects.get()
        self.assertEqual((campaign.name, campaign.service, campaign.rows.count()), ("Acme Fan Sale", acme, 2))

    def test_a_file_with_only_the_campaign_id_keeps_the_name_we_know(self):
        save(self.upload, self.file("2026-11-19"))
        save(self.upload, parse(io.StringIO("Day,Campaign ID,Impr.\n2026-11-20,1001,40\n2026-11-20,2002,5\n"), DataSource.GOOGLE))
        self.assertEqual(dict(Campaign.objects.values_list("external_id", "name")), {"1001": "SSG Fan Sale", "2002": "2002"})
        self.assertEqual(Campaign.objects.get(external_id="1001").rows.count(), 2)

    def test_nothing_to_save(self):
        self.assertEqual(save(self.upload, google("")), 0)
        self.assertEqual(Campaign.objects.count(), 0)
        self.upload.refresh_from_db()
        self.assertIsNone(self.upload.last_sync_at)

    def test_a_failed_save_leaves_no_half_import(self):
        save(self.upload, self.file("2026-11-19"))
        broken = self.file("2026-11-19", "2026-11-20", impressions=7)
        broken.rows[1]["impressions"] = -1  # the database refuses a negative count
        with self.assertRaises(Exception):
            save(self.upload, broken)
        self.assertEqual(dict(MetricRow.objects.values_list("day", "impressions")), {D19: 100})


class PlacementFileTests(TestCase):
    HEAD = "Day,Campaign,Campaign ID,Placement,Impr.,Clicks,Cost,Currency code\n"

    def setUp(self):
        self.source = make.source()
        save(self.source, google("2026-11-19,SSG Fan Sale,1001,G,2,3,,BDT,100,5,10,0\n"))

    def placements(self, lines):
        return google(lines, head=self.HEAD)

    def test_a_file_with_a_placement_column_fills_the_placement_rows_only(self):
        parsed = self.placements(
            "2026-11-19,SSG Fan Sale,1001,youtube.com,60,3,6.00,BDT\n"
            "2026-11-19,SSG Fan Sale,1001,prothomalo.com,40,2,4.00,BDT\n"
        )
        self.assertEqual(parsed.errors, [])
        self.assertEqual(parsed.rows[0]["placement"], "youtube.com")
        self.assertEqual(save(self.source, parsed), 2)
        self.assertEqual(totals(PlacementRow), (100, 5, Decimal("10.00")))
        # The ad-level numbers of the same day are untouched, and nothing was added to them.
        self.assertEqual(totals(MetricRow), (100, 5, Decimal("10.00")))
        self.assertEqual(Campaign.objects.count(), 1)

    def test_importing_placements_again_changes_nothing(self):
        lines = "2026-11-19,SSG Fan Sale,1001,youtube.com,60,3,6.00,BDT\n"
        save(self.source, self.placements(lines))
        save(self.source, self.placements(lines))
        self.assertEqual((PlacementRow.objects.count(), totals(PlacementRow)), (1, (60, 3, Decimal("6.00"))))

    def test_an_ad_level_file_does_not_wipe_the_placements(self):
        save(self.source, self.placements("2026-11-19,SSG Fan Sale,1001,youtube.com,60,3,6.00,BDT\n"))
        save(self.source, google("2026-11-19,SSG Fan Sale,1001,G,2,3,,BDT,120,5,10,0\n"))
        self.assertEqual(PlacementRow.objects.count(), 1)
        self.assertEqual(totals(MetricRow)[0], 120)

    def test_the_same_placement_twice_on_a_day_is_added_together(self):
        # Meta lists "Feed" once for Facebook and once for Instagram.
        parsed = meta(
            "Day,Campaign name,Campaign ID,Placement,Impressions,Link clicks,Amount spent (BDT)\n"
            "2026-11-19,SSG Reels,120001,Feed,60,3,6\n"
            "2026-11-19,SSG Reels,120001,Feed,40,2,4\n"
            "2026-11-19,SSG Reels,120001,Stories,10,1,1\n"
        )
        self.assertEqual(parsed.errors, [])
        source = make.source(platform=DataSource.META, account_id="act_77")
        self.assertEqual(save(source, parsed), 2)
        self.assertEqual(dict(PlacementRow.objects.values_list("placement", "impressions")), {"Feed": 100, "Stories": 10})

    def test_placement_days_of_an_automatic_source_are_protected_too(self):
        script = make.source(method=DataSource.SCRIPT)
        lines = "2026-11-19,SSG Fan Sale,1001,youtube.com,60,3,6.00,BDT\n"
        save(script, self.placements(lines))
        with self.assertRaises(Refused):
            save(self.source, self.placements(lines))
        # But an ad-level file for that day is fine: the script has no ad-level rows there.
        self.assertEqual(save(self.source, google("2026-11-19,SSG Fan Sale,1001,G,2,3,,BDT,100,5,10,0\n")), 1)


class ModuleTests(TestCase):
    def test_an_unknown_platform_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            parse(io.BytesIO(b"Day,Campaign,Impr.\n"), "tiktok")

    def test_refused_is_what_callers_catch(self):
        self.assertTrue(issubclass(csv_import.Refused, Exception))
