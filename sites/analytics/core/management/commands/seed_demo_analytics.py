import random
import secrets
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core import matching
from core.models import (
    Campaign, ClientUser, Company, DataSource, MatchRule, MetricRow, PlacementRow, Report, Service,
)

DAYS = 45

# company, client login, [(service kind, title, naming-rule text)]
COMPANIES = [
    ("Demo Electric Ltd", "client@demo-electric.test", [
        (Service.GOOGLE_ADS, "Google Ads", "DEL"),
        (Service.META_ADS, "Meta Ads", "DEL"),
    ]),
    ("Demo Sarees", "client@demo-sarees.test", [
        (Service.META_ADS, "Meta Ads", "Sarees"),
    ]),
]

# platform, campaign name, [(ad group, ad, link)]
CAMPAIGNS = [
    (DataSource.GOOGLE, "DEL | Search | Fans", [("Ceiling fans", "Fan sale: responsive search ad", "https://example.com/fans")]),
    (DataSource.GOOGLE, "DEL | Display | Winter offer", [("Remarketing", "Winter banner 300x250", "https://example.com/winter")]),
    (DataSource.GOOGLE, "Brand test (not assigned)", [("Test", "Test ad", "https://example.com/")]),
    (DataSource.META, "DEL | Awareness | Reels", [("Dhaka 25-44", "Reel: factory tour", "https://example.com/about")]),
    (DataSource.META, "Sarees | Sales | Eid collection", [
        ("Women 22-45", "Carousel: Jamdani", "https://example.com/eid"),
        ("Lookalike 1%", "Video: weaving", "https://example.com/eid"),
    ]),
    (DataSource.META, "Sarees | Engagement | Bridal", [("Brides", "Photo: bridal set", "https://example.com/bridal")]),
]
PLACEMENTS = {
    DataSource.GOOGLE: ["youtube.com", "prothomalo.com", "Mobile app: weather"],
    DataSource.META: ["Facebook Feed", "Instagram Reels", "Instagram Stories"],
}


class Command(BaseCommand):
    help = (
        "Sample companies, campaigns, numbers, reports and client logins for trying the site on your own "
        "computer. Refuses to run when the site already has companies, unless --reset (which deletes them all)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete every company, data source and client user first.")

    @transaction.atomic
    def handle(self, *args, reset=False, **options):
        if reset:
            Company.objects.all().delete()
            DataSource.objects.all().delete()
        elif Company.objects.exists() or DataSource.objects.exists():
            raise CommandError("This site already has data. Nothing was changed (use --reset to replace everything).")

        rng = random.Random(7)  # the same numbers every time
        today = timezone.localdate()
        sources = {
            DataSource.GOOGLE: DataSource.objects.create(
                platform=DataSource.GOOGLE, label="Demo Google Ads", account_id="111-222-3333", currency="BDT",
                last_sync_at=timezone.now()),
            DataSource.META: DataSource.objects.create(
                platform=DataSource.META, label="Demo Meta Ads", account_id="act_1234567890", currency="BDT",
                last_sync_at=timezone.now()),
        }

        for number, (platform, name, ads) in enumerate(CAMPAIGNS, start=1):
            campaign = Campaign.objects.create(source=sources[platform], external_id=f"demo-{number}", name=name)
            rows, placements = [], []
            for back in range(DAYS):
                day = today - timedelta(days=back)
                for ad_number, (ad_group, ad, link) in enumerate(ads, start=1):
                    impressions = rng.randint(800, 9000)
                    clicks = int(impressions * rng.uniform(0.008, 0.045))
                    rows.append(MetricRow(
                        campaign=campaign, day=day, ad_group_id=f"g{number}{ad_number}", ad_group_name=ad_group,
                        ad_id=f"a{number}{ad_number}", ad_name=ad, final_url=link, impressions=impressions, clicks=clicks,
                        cost=Decimal(clicks) * Decimal(str(round(rng.uniform(2.5, 9.0), 2))),
                        conversions=Decimal(int(clicks * rng.uniform(0.01, 0.06))), currency="BDT"))
                for placement in PLACEMENTS[platform]:
                    impressions = rng.randint(200, 3000)
                    clicks = int(impressions * rng.uniform(0.005, 0.03))
                    placements.append(PlacementRow(
                        campaign=campaign, day=day, placement=placement, impressions=impressions, clicks=clicks,
                        cost=Decimal(clicks) * Decimal("4.20"), currency="BDT"))
            MetricRow.objects.bulk_create(rows)
            PlacementRow.objects.bulk_create(placements)

        logins = []
        for company_name, email, services in COMPANIES:
            company = Company.objects.create(name=company_name, slug=company_name.lower().replace(" ", "-"))
            for kind, title, text in services:
                service = Service.objects.create(company=company, kind=kind, title=title)
                platform = DataSource.GOOGLE if kind == Service.GOOGLE_ADS else DataSource.META
                MatchRule.objects.create(
                    service=service, method=MatchRule.NAME, platform=platform, field=MatchRule.CAMPAIGN,
                    comparison=MatchRule.STARTS_WITH, text=text)
                slug = f"{company.slug}-{kind.replace('_', '-')}"
                Report.objects.create(
                    service=service, title=f"{title}: campaigns", slug=f"{slug}-campaigns", level=Report.CAMPAIGN,
                    columns=["campaign", "impressions", "clicks", "ctr", "cost", "cpc"], is_shared=True)
                # No cost here: this is the report to check that a hidden column stays hidden.
                Report.objects.create(
                    service=service, title=f"{title}: ads and links", slug=f"{slug}-ads", level=Report.AD,
                    columns=["campaign", "ad", "final_url", "impressions", "clicks"], is_shared=True)
                Report.objects.create(
                    service=service, title=f"{title}: placements", slug=f"{slug}-placements", level=Report.PLACEMENT,
                    columns=["placement", "impressions", "clicks"], is_shared=True)
            password = secrets.token_urlsafe(9)
            user = ClientUser(company=company, email=email, name=f"{company_name} client", must_change_password=False)
            user.set_password(password)
            user.save()
            logins.append((email, password))

        matching.apply_rules()
        waiting = Campaign.objects.filter(service__isnull=True).count()
        self.stdout.write(self.style.SUCCESS(
            f"Sample data ready: {len(COMPANIES)} companies, {len(CAMPAIGNS)} campaigns ({waiting} unassigned), {DAYS} days."))
        self.stdout.write("Client logins for the analytics site (shown only now):")
        for email, password in logins:
            self.stdout.write(f"  {email}   {password}")
