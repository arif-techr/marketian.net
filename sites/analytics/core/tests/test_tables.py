from datetime import date, datetime, timedelta, timezone as tz
from decimal import Decimal
from unittest import mock

from django.http import QueryDict
from django.test import SimpleTestCase, TestCase

from core.columns import COLUMNS, columns_for
from core.models import DataSource, Report
from core.tables import build_table, date_range, service_headline

from . import factories as make

D1, D2, D3 = date(2026, 11, 19), date(2026, 11, 20), date(2026, 11, 21)


def keys(table):
    return [column.key for column in table.columns]


class ColumnTests(SimpleTestCase):
    def test_the_catalogue(self):
        self.assertEqual(
            list(COLUMNS),
            ["day", "campaign", "ad_group", "ad", "content", "final_url", "placement", "impressions", "clicks", "ctr", "cost", "cpc", "conversions"],
        )
        for key, column in COLUMNS.items():
            self.assertEqual(column.key, key)
            self.assertIn(column.kind, ("dimension", "metric"))
            self.assertTrue(column.label)

    def test_each_level_has_its_own_columns(self):
        def for_level(level):
            return [column.key for column in columns_for(level)]

        self.assertEqual(for_level("campaign"), ["day", "campaign", "impressions", "clicks", "ctr", "cost", "cpc", "conversions"])
        self.assertEqual(for_level("ad_group"), ["day", "campaign", "ad_group", "impressions", "clicks", "ctr", "cost", "cpc", "conversions"])
        self.assertEqual(
            for_level("ad"),
            ["day", "campaign", "ad_group", "ad", "content", "final_url", "impressions", "clicks", "ctr", "cost", "cpc", "conversions"],
        )
        # Placement rows carry no conversions.
        self.assertEqual(for_level("placement"), ["day", "campaign", "placement", "impressions", "clicks", "ctr", "cost", "cpc"])
        self.assertEqual(for_level("nonsense"), [])


class BuildTableTests(TestCase):
    def setUp(self):
        self.service = make.service("Super Star Group")
        self.source = make.source()
        self.fan = make.campaign(self.source, "SSG Fan Sale", service=self.service)
        self.light = make.campaign(self.source, "SSG Lights", service=self.service)
        make.row(self.fan, D1, "Ceiling", "Video", impressions=1000, clicks=50, cost="200.50", conversions="2")
        make.row(self.fan, D2, "Ceiling", "Video", impressions=500, clicks=25, cost="99.50", conversions="1.5")
        make.row(self.fan, D2, "Table", "Banner", impressions=300, clicks=0, cost="10", conversions="0")
        make.row(self.light, D2, "LED", "Carousel", impressions=200, clicks=10, cost="40", conversions="1")

    def table(self, columns, level=Report.CAMPAIGN, day_from=D1, day_to=D3, service=None):
        return build_table(make.report(service or self.service, columns, level=level), day_from, day_to)

    def test_rows_are_summed_per_campaign_with_totals(self):
        table = self.table(["campaign", "impressions", "clicks", "cost", "conversions"])
        self.assertEqual(keys(table), ["campaign", "impressions", "clicks", "cost", "conversions"])
        self.assertEqual(table.rows, [
            {"campaign": "SSG Fan Sale", "impressions": 1800, "clicks": 75, "cost": Decimal("310"), "conversions": Decimal("3.5")},
            {"campaign": "SSG Lights", "impressions": 200, "clicks": 10, "cost": Decimal("40"), "conversions": Decimal("1")},
        ])
        self.assertEqual(table.totals, {"impressions": 2000, "clicks": 85, "cost": Decimal("350"), "conversions": Decimal("4.5")})
        self.assertEqual(table.currency, "BDT")

    def test_ctr_and_cpc(self):
        table = self.table(["campaign", "ctr", "cpc"])
        fan, light = table.rows
        self.assertEqual(fan["ctr"], Decimal("75") / Decimal("1800"))
        self.assertAlmostEqual(fan["ctr"], Decimal("0.041667"), places=6)
        self.assertAlmostEqual(fan["cpc"], Decimal("4.1333"), places=4)
        self.assertEqual(light["ctr"], Decimal("0.05"))
        self.assertEqual(light["cpc"], Decimal("4"))
        self.assertEqual(table.totals["ctr"], Decimal("85") / Decimal("2000"))
        self.assertAlmostEqual(table.totals["cpc"], Decimal("4.1176"), places=4)

    def test_nothing_is_divided_by_zero(self):
        idle = make.campaign(self.source, "Paused", service=self.service)
        make.row(idle, D2, impressions=0, clicks=0, cost="0")
        seen_not_clicked = make.campaign(self.source, "Seen", service=self.service)
        make.row(seen_not_clicked, D2, impressions=10, clicks=0, cost="1")
        rows = {row["campaign"]: row for row in self.table(["campaign", "ctr", "cpc"]).rows}
        self.assertIsNone(rows["Paused"]["ctr"])
        self.assertIsNone(rows["Paused"]["cpc"])
        self.assertEqual(rows["Seen"]["ctr"], 0)
        self.assertIsNone(rows["Seen"]["cpc"])

        empty = self.table(["campaign", "ctr", "cpc"], day_from=date(2020, 1, 1), day_to=date(2020, 1, 2))
        self.assertEqual(empty.rows, [])
        self.assertEqual(empty.totals, {"ctr": None, "cpc": None})

    def test_a_column_that_is_not_shared_is_nowhere_in_the_result(self):
        table = self.table(["campaign", "impressions", "clicks"])
        self.assertEqual(keys(table), ["campaign", "impressions", "clicks"])
        for row in table.rows:
            self.assertEqual(set(row), {"campaign", "impressions", "clicks"})
        self.assertEqual(set(table.totals), {"impressions", "clicks"})
        # No money column is shown, so not even the currency is given.
        self.assertIsNone(table.currency)
        self.assertNotIn("310", repr(table))
        self.assertNotIn("350", repr(table))

    def test_every_single_column_can_be_left_out(self):
        everything = [column.key for column in columns_for(Report.AD)]
        for hidden in everything:
            shared = [key for key in everything if key != hidden]
            table = self.table(shared, level=Report.AD)
            self.assertEqual(keys(table), shared)
            for row in table.rows:
                self.assertEqual(list(row), shared, hidden)
            self.assertNotIn(hidden, table.totals)

    def test_columns_of_another_level_and_unknown_columns_are_ignored(self):
        table = self.table(["placement", "ad", "final_url", "password", "campaign", "clicks"])
        self.assertEqual(keys(table), ["campaign", "clicks"])
        self.assertEqual(set(table.rows[0]), {"campaign", "clicks"})

    def test_columns_come_in_the_catalogue_order_whatever_order_was_saved(self):
        self.assertEqual(keys(self.table(["cost", "clicks", "campaign", "day"])), ["day", "campaign", "clicks", "cost"])

    def test_a_report_with_no_columns_shows_nothing(self):
        table = self.table([])
        self.assertEqual((table.columns, table.rows, table.totals, table.currency), ([], [], {}, None))

    def test_the_dates_are_inclusive(self):
        table = self.table(["day", "impressions"], day_from=D2, day_to=D2)
        self.assertEqual(table.rows, [{"day": D2, "impressions": 1000}])
        make.row(self.light, D2 - timedelta(days=2), impressions=7)
        make.row(self.light, D3 + timedelta(days=1), impressions=9)
        table = self.table(["day", "impressions"], day_from=D1, day_to=D3)
        self.assertEqual(table.rows, [{"day": D1, "impressions": 1000}, {"day": D2, "impressions": 1000}])
        self.assertEqual(table.totals, {"impressions": 2000})

    def test_rows_of_other_services_and_unassigned_campaigns_are_left_out(self):
        other = make.service("Acme Ltd")
        make.row(make.campaign(self.source, "Acme bulbs", service=other), D2, impressions=5000, clicks=400, cost="900")
        make.row(make.campaign(self.source, "Nobody's"), D2, impressions=7000, clicks=700, cost="800")
        table = self.table(["campaign", "impressions"])
        self.assertEqual([row["campaign"] for row in table.rows], ["SSG Fan Sale", "SSG Lights"])
        self.assertEqual(table.totals, {"impressions": 2000})
        self.assertEqual(self.table(["campaign", "impressions"], service=other).totals, {"impressions": 5000})

    def test_with_no_dimension_there_is_one_row(self):
        table = self.table(["impressions", "clicks"])
        self.assertEqual(table.rows, [{"impressions": 2000, "clicks": 85}])

    def test_the_ad_level_groups_by_ad_group_and_ad(self):
        table = self.table(["campaign", "ad_group", "ad", "clicks"], level=Report.AD)
        self.assertEqual(table.rows, [
            {"campaign": "SSG Fan Sale", "ad_group": "Ceiling", "ad": "Video", "clicks": 75},
            {"campaign": "SSG Fan Sale", "ad_group": "Table", "ad": "Banner", "clicks": 0},
            {"campaign": "SSG Lights", "ad_group": "LED", "ad": "Carousel", "clicks": 10},
        ])
        by_group = self.table(["ad_group", "clicks"], level=Report.AD_GROUP)
        self.assertEqual(by_group.rows, [
            {"ad_group": "Ceiling", "clicks": 75}, {"ad_group": "LED", "clicks": 10}, {"ad_group": "Table", "clicks": 0},
        ])

    def test_a_renamed_ad_group_is_one_row_under_its_latest_name(self):
        row = self.fan.rows.get(day=D2, ad_group_id="Ceiling")
        row.ad_group_name = "Ceiling fans 2026"
        row.save()
        table = self.table(["ad_group", "clicks"], level=Report.AD_GROUP)
        self.assertIn({"ad_group": "Ceiling fans 2026", "clicks": 75}, table.rows)
        self.assertEqual(len(table.rows), 3)

    def test_an_ad_without_a_name_shows_its_id(self):
        row = self.light.rows.get()
        row.ad_name = ""
        row.save()
        table = self.table(["ad", "clicks"], level=Report.AD)
        self.assertIn({"ad": "Carousel", "clicks": 10}, table.rows)

    def test_the_link_is_a_column_of_the_ad_level(self):
        make.row(self.light, D3, "LED", "Carousel", url="https://superstar.example/led", clicks=4)
        table = self.table(["final_url", "clicks"], level=Report.AD)
        self.assertIn({"final_url": "https://superstar.example/led", "clicks": 4}, table.rows)

    def test_the_placement_level_reads_placement_rows_only(self):
        make.placement(self.fan, "Facebook Feed", D2, impressions=70, clicks=7, cost="14")
        make.placement(self.fan, "Instagram Stories", D2, impressions=30, clicks=3, cost="6")
        make.placement(self.fan, "Facebook Feed", D3, impressions=10, clicks=1, cost="2")
        table = self.table(["placement", "impressions", "clicks", "cost", "conversions"], level=Report.PLACEMENT)
        self.assertEqual(keys(table), ["placement", "impressions", "clicks", "cost"])
        self.assertEqual(table.rows, [
            {"placement": "Facebook Feed", "impressions": 80, "clicks": 8, "cost": Decimal("16")},
            {"placement": "Instagram Stories", "impressions": 30, "clicks": 3, "cost": Decimal("6")},
        ])
        self.assertEqual(table.totals, {"impressions": 110, "clicks": 11, "cost": Decimal("22")})
        # And the other levels never add the placement numbers on top.
        self.assertEqual(self.table(["impressions"]).totals, {"impressions": 2000})

    def test_mixed_currencies_are_never_added_up(self):
        dollars = make.campaign(make.source(account_id="555", currency="USD"), "SSG export", service=self.service)
        make.row(dollars, D2, impressions=100, clicks=5, cost="12", currency="USD")
        table = self.table(["campaign", "impressions", "clicks", "cost", "cpc"])
        self.assertIsNone(table.currency)
        self.assertEqual(table.totals, {"impressions": 2100, "clicks": 90})
        for row in table.rows:
            self.assertIsNone(row["cost"])
            self.assertIsNone(row["cpc"])
        # Without a money column the mix doesn't matter.
        self.assertEqual(self.table(["impressions"]).totals, {"impressions": 2100})

    def test_one_currency_is_named(self):
        self.assertEqual(self.table(["cost"]).currency, "BDT")
        self.assertEqual(self.table(["campaign", "cpc"]).currency, "BDT")
        self.assertIsNone(self.table(["cost"], day_from=date(2020, 1, 1), day_to=date(2020, 1, 2)).currency)

    def test_it_says_when_the_data_was_last_updated(self):
        self.assertIsNone(self.table(["clicks"]).updated_at)
        older, newer = datetime(2026, 11, 20, 8, tzinfo=tz.utc), datetime(2026, 11, 21, 9, tzinfo=tz.utc)
        DataSource.objects.filter(pk=self.source.pk).update(last_sync_at=older)
        self.assertEqual(self.table(["clicks"]).updated_at, older)
        # A source that feeds another service doesn't count.
        elsewhere = make.source(account_id="777")
        make.campaign(elsewhere, "Acme", service=make.service("Acme Ltd"))
        DataSource.objects.filter(pk=elsewhere.pk).update(last_sync_at=newer)
        self.assertEqual(self.table(["clicks"]).updated_at, older)
        # A second source of this service that arrived later does.
        make.campaign(elsewhere, "SSG too", service=self.service)
        self.assertEqual(self.table(["clicks"]).updated_at, newer)


class HeadlineTests(TestCase):
    def setUp(self):
        self.service = make.service("Super Star Group")
        self.source = make.source()
        self.fan = make.campaign(self.source, "SSG Fan Sale", service=self.service)
        make.row(self.fan, D1, impressions=1000, clicks=50, cost="200")
        make.row(self.fan, D2, impressions=500, clicks=25, cost="100")
        make.row(self.fan, D3 + timedelta(days=5), impressions=9, clicks=9, cost="9")
        other = make.service("Acme Ltd")
        make.row(make.campaign(self.source, "Acme bulbs", service=other), D2, impressions=77, clicks=7, cost="70")
        self.other = other

    def headline(self, *reports):
        return service_headline(self.service, list(reports), D1, D3)

    def test_a_number_appears_only_if_some_report_shares_that_column(self):
        plain = make.report(self.service, ["campaign", "impressions"])
        self.assertEqual(self.headline(plain), {"impressions": 1500})
        with_clicks = make.report(self.service, ["day", "clicks"])
        self.assertEqual(self.headline(plain, with_clicks), {"impressions": 1500, "clicks": 75})
        with_cost = make.report(self.service, ["cost"])
        self.assertEqual(
            self.headline(plain, with_clicks, with_cost),
            {"impressions": 1500, "clicks": 75, "cost": Decimal("300"), "currency": "BDT"},
        )

    def test_no_reports_no_numbers(self):
        self.assertEqual(self.headline(), {})
        self.assertEqual(self.headline(make.report(self.service, ["campaign", "ctr"])), {})

    def test_a_report_of_another_service_shares_nothing_here(self):
        theirs = make.report(self.other, ["impressions", "clicks", "cost"])
        self.assertEqual(self.headline(theirs), {})
        mine = make.report(self.service, ["clicks"])
        self.assertEqual(self.headline(theirs, mine), {"clicks": 75})

    def test_mixed_currencies_leave_the_cost_out(self):
        dollars = make.campaign(make.source(account_id="555", currency="USD"), "SSG export", service=self.service)
        make.row(dollars, D2, impressions=100, clicks=5, cost="12", currency="USD")
        report = make.report(self.service, ["impressions", "clicks", "cost"])
        self.assertEqual(self.headline(report), {"impressions": 1600, "clicks": 80})

    def test_only_placement_reports_means_placement_numbers(self):
        make.placement(self.fan, "Feed", D2, impressions=40, clicks=4, cost="8")
        by_placement = make.report(self.service, ["placement", "impressions", "cost"], level=Report.PLACEMENT)
        self.assertEqual(self.headline(by_placement), {"impressions": 40, "cost": Decimal("8"), "currency": "BDT"})
        by_campaign = make.report(self.service, ["campaign", "impressions"])
        self.assertEqual(self.headline(by_placement, by_campaign), {"impressions": 1500, "cost": Decimal("300"), "currency": "BDT"})


@mock.patch("core.tables.timezone.localdate", return_value=date(2026, 11, 27))
class DateRangeTests(SimpleTestCase):
    TODAY = date(2026, 11, 27)

    def range(self, query, default_days=30):
        return date_range(QueryDict(query), default_days)

    def test_the_buttons(self, _):
        self.assertEqual(self.range("range=today"), (self.TODAY, self.TODAY))
        self.assertEqual(self.range("range=7"), (date(2026, 11, 21), self.TODAY))
        self.assertEqual(self.range("range=30"), (date(2026, 10, 29), self.TODAY))
        self.assertEqual(self.range("range=90"), (date(2026, 8, 30), self.TODAY))

    def test_nothing_chosen_is_the_report_s_own_default(self, _):
        self.assertEqual(self.range(""), (date(2026, 10, 29), self.TODAY))
        self.assertEqual(self.range("", default_days=7), (date(2026, 11, 21), self.TODAY))
        self.assertEqual(self.range("", default_days=1), (self.TODAY, self.TODAY))
        self.assertEqual(self.range("", default_days=0), (self.TODAY, self.TODAY))

    def test_custom_dates(self, _):
        self.assertEqual(self.range("from=2026-11-01&to=2026-11-15"), (date(2026, 11, 1), date(2026, 11, 15)))
        self.assertEqual(self.range("from=2026-11-10&to=2026-11-10"), (date(2026, 11, 10), date(2026, 11, 10)))
        self.assertEqual(self.range("from=2026-11-01"), (date(2026, 11, 1), self.TODAY))

    def test_bad_dates_fall_back_to_the_default(self, _):
        default = (date(2026, 10, 29), self.TODAY)
        for query in (
            "from=yesterday&to=2026-11-15", "from=2026-13-45&to=2026-11-15", "from=&to=", "from=2026-11-01&to=nope",
            "from=2026-11-20&to=2026-11-01", "from=2026-12-25", "from='; drop table--", "range=365", "range=abc", "to=2026-11-15",
        ):
            self.assertEqual(self.range(query), default, query)

    def test_it_takes_a_plain_dict_too(self, _):
        self.assertEqual(date_range({"range": "7"}, 30), (date(2026, 11, 21), self.TODAY))
