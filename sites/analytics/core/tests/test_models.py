from django.db import IntegrityError, transaction
from django.test import TestCase

from core.models import Campaign, ClientUser, MetricRow, PlacementRow, ReportAccess

from . import factories as make


class ClientUserTests(TestCase):
    def setUp(self):
        self.company = make.service().company

    def test_the_password_is_stored_as_a_hash(self):
        user = ClientUser(company=self.company, email="Client@Example.com", name="Client")
        user.set_password("correct horse battery")
        user.save()
        user.refresh_from_db()
        self.assertNotIn("correct horse", user.password)
        self.assertTrue(user.check_password("correct horse battery"))
        self.assertFalse(user.check_password("wrong"))
        self.assertFalse(user.check_password(""))

    def test_a_user_with_no_password_set_can_never_sign_in(self):
        user = ClientUser.objects.create(company=self.company, email="new@example.com")
        self.assertFalse(user.check_password(""))
        self.assertFalse(user.check_password("anything"))

    def test_the_email_is_kept_in_lower_case_and_is_unique(self):
        ClientUser.objects.create(company=self.company, email=" Client@Example.com ")
        self.assertTrue(ClientUser.objects.filter(email="client@example.com").exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            ClientUser.objects.create(company=self.company, email="CLIENT@example.com")

    def test_a_new_user_must_pick_their_own_password(self):
        self.assertTrue(ClientUser.objects.create(company=self.company, email="a@example.com").must_change_password)


class UniqueRowTests(TestCase):
    """The database itself refuses a second copy of the same row: no double counting."""

    def setUp(self):
        self.campaign = make.campaign(make.source(), "SSG Fan Sale", external_id="42")

    def refused(self, create):
        with self.assertRaises(IntegrityError), transaction.atomic():
            create()

    def test_one_campaign_per_source_and_id(self):
        self.refused(lambda: Campaign.objects.create(source=self.campaign.source, external_id="42", name="Again"))

    def test_one_row_per_campaign_day_ad_group_and_ad(self):
        make.row(self.campaign, ad_group="g", ad="a")
        make.row(self.campaign, ad_group="g", ad="b")
        self.refused(lambda: make.row(self.campaign, ad_group="g", ad="a"))
        self.assertEqual(MetricRow.objects.count(), 2)

    def test_one_placement_row_per_campaign_day_and_placement(self):
        make.placement(self.campaign, "Feed")
        self.refused(lambda: make.placement(self.campaign, "Feed"))
        self.assertEqual(PlacementRow.objects.count(), 1)

    def test_one_access_row_per_user_and_report(self):
        service = make.service()
        user = ClientUser.objects.create(company=service.company, email="a@example.com")
        report = make.report(service, ["campaign"])
        ReportAccess.objects.create(user=user, report=report)
        self.refused(lambda: ReportAccess.objects.create(user=user, report=report))
