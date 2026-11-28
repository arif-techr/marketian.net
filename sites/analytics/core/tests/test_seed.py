from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from core.models import Campaign, ClientUser, Company, Report
from core.tables import build_table, date_range


class SeedDemoTests(TestCase):
    """seed_demo_analytics: sample data for trying the site on a PC."""

    def seed(self, *args):
        out = StringIO()
        call_command("seed_demo_analytics", *args, stdout=out)
        return out.getvalue()

    def test_fills_an_empty_site(self):
        printed = self.seed()
        self.assertEqual(Company.objects.count(), 2)
        self.assertEqual(Campaign.objects.count(), 6)
        self.assertEqual(Campaign.objects.filter(service__isnull=True).count(), 1)  # one left for the Unassigned list
        # A campaign never lands with the other company.
        for campaign in Campaign.objects.filter(name__startswith="Sarees"):
            self.assertEqual(campaign.service.company.name, "Demo Sarees")

        user = ClientUser.objects.get(email="client@demo-sarees.test")
        password = next(line.split()[-1] for line in printed.splitlines() if "demo-sarees" in line)
        self.assertTrue(user.check_password(password))

        report = Report.objects.get(slug="demo-sarees-meta-ads-campaigns")
        table = build_table(report, *date_range({}, report.default_days))
        self.assertEqual(len(table.rows), 2)
        self.assertGreater(table.totals["impressions"], 0)

    def test_refuses_a_site_that_has_data_unless_reset(self):
        self.seed()
        with self.assertRaises(CommandError):
            self.seed()
        self.seed("--reset")
        self.assertEqual((Company.objects.count(), Campaign.objects.count()), (2, 6))
