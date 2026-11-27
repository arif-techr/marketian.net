"""Short ways to make the rows the tests need."""

from datetime import date
from decimal import Decimal

from core.models import Campaign, Company, DataSource, MetricRow, PlacementRow, Report, Service

DAY = date(2026, 11, 20)


def service(company="Super Star Group", kind=Service.GOOGLE_ADS, title="Google Ads"):
    from django.utils.text import slugify

    owner = Company.objects.get_or_create(name=company, defaults={"slug": slugify(company)})[0]
    return Service.objects.create(company=owner, kind=kind, title=title)


def source(platform=DataSource.GOOGLE, account_id="111-222-3333", method=DataSource.UPLOAD, currency="BDT", label=""):
    return DataSource.objects.create(
        platform=platform, account_id=account_id, method=method, currency=currency,
        label=label or f"{platform} {account_id} {method}",
    )


def campaign(data_source, name, external_id=None, service=None):
    return Campaign.objects.create(source=data_source, name=name, external_id=external_id or name, service=service)


def row(owner, day=DAY, ad_group="", ad="", url="", impressions=0, clicks=0, cost="0", conversions="0", currency="BDT"):
    return MetricRow.objects.create(
        campaign=owner, day=day, ad_group_id=ad_group, ad_group_name=ad_group, ad_id=ad, ad_name=ad, final_url=url,
        impressions=impressions, clicks=clicks, cost=Decimal(cost), conversions=Decimal(conversions), currency=currency,
    )


def placement(owner, name, day=DAY, impressions=0, clicks=0, cost="0", currency="BDT"):
    return PlacementRow.objects.create(
        campaign=owner, day=day, placement=name, impressions=impressions, clicks=clicks, cost=Decimal(cost), currency=currency,
    )


def report(owner, columns, level=Report.CAMPAIGN, slug=None, shared=True):
    slug = slug or f"report-{Report.objects.count() + 1}"
    return Report.objects.create(service=owner, title=slug, slug=slug, level=level, columns=columns, is_shared=shared)
