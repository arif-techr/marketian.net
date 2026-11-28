"""
Builds what a client sees: a report's table, a service's headline numbers, the date range.

The rule that matters most: a column the owner did not tick for a report (Report.columns) is
nowhere in the result. Not in the columns, not in a row, not in the totals. So whatever is done
with a Table afterwards (a page, a CSV file) cannot leak it.

Numbers are added up as they were stored. Two currencies are never added together: when the
rows of a table mix currencies, it has no cost and no CPC at all.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.db.models import Max, Sum
from django.utils import timezone

from .columns import DIMENSION, columns_for
from .models import DataSource, MetricRow, PlacementRow, Report

# What makes two rows "the same" for each dimension column. Ids, not names: a renamed ad group
# stays one row. An ad group id is only looked at inside its campaign.
GROUP_BY = {
    "day": ("day",),
    "campaign": ("campaign_id",),
    "ad_group": ("campaign_id", "ad_group_id"),
    "ad": ("campaign_id", "ad_group_id", "ad_id"),
    "content": ("campaign_id", "ad_group_id", "ad_id"),
    "final_url": ("final_url",),
    "placement": ("placement",),
}
# The name shown for a dimension that is grouped by id, and what to show when it has no name
# (a Google ad often has only its id).
NAMES = {
    "campaign": ("campaign__name", None), "ad_group": ("ad_group_name", "ad_group_id"), "ad": ("ad_name", "ad_id"),
    "content": ("content", None),
}
SUMS = ("impressions", "clicks", "cost", "conversions")
MONEY = ("cost", "cpc")


def nothing():
    return {"impressions": 0, "clicks": 0, "cost": Decimal(0), "conversions": Decimal(0)}


@dataclass
class Table:
    columns: list  # the shared columns of core.columns, in order
    rows: list  # one dict per row: {column key: value}
    totals: dict  # {metric key: value} over all rows
    currency: str | None  # the currency of cost and CPC; None when they aren't shown
    updated_at: datetime | None  # when the data of this service last arrived


def ratio(top, bottom):
    """top / bottom, or None when there is nothing to divide by."""
    return Decimal(top) / Decimal(bottom) if bottom else None


def metrics(sums, shown, mixed):
    """The metric values of one row (or of the totals) from its sums, shared columns only."""
    values = {
        "impressions": sums["impressions"],
        "clicks": sums["clicks"],
        "ctr": ratio(sums["clicks"], sums["impressions"]),
        "cost": None if mixed else sums["cost"],
        "cpc": None if mixed else ratio(sums["cost"], sums["clicks"]),
        "conversions": sums["conversions"],
    }
    return {key: values[key] for key in shown if key in values}


def shown_value(line, key):
    """What a dimension cell shows for one group of rows."""
    if key not in NAMES:
        return line[GROUP_BY[key][0]]
    name, fallback = NAMES[key]
    return line[name] or (line[fallback] if fallback else "")


def build_table(report, day_from, day_to):
    """The report's table for these days (both included): the rows of the campaigns assigned to
    the report's service, grouped by the dimension columns the report shares, numbers summed.

    ctr is clicks / impressions and cpc is cost / clicks, as fractions, None when the divisor is 0.
    """
    wanted = set(report.columns or ())
    columns = [column for column in columns_for(report.level) if column.key in wanted]
    shown = [column.key for column in columns]
    updated_at = DataSource.objects.filter(campaigns__service=report.service).aggregate(latest=Max("last_sync_at"))["latest"]
    if not columns:
        return Table([], [], {}, None, updated_at)

    # Placements are a breakdown of their own, kept apart from the other levels' rows.
    model = PlacementRow if report.level == Report.PLACEMENT else MetricRow
    dimensions = [column.key for column in columns if column.kind == DIMENSION]
    identity = list(dict.fromkeys(field for key in dimensions for field in GROUP_BY[key]))
    names = [NAMES[key][0] for key in dimensions if key in NAMES]
    sums = [name for name in SUMS if hasattr(model, name)]
    with_money = any(key in shown for key in MONEY)

    found = (
        model.objects.filter(campaign__service=report.service, day__gte=day_from, day__lte=day_to)
        .values(*identity, *names, "currency")
        .annotate(last_day=Max("day"), **{f"sum_{name}": Sum(name) for name in sums})
    )

    # The database groups by name too, so a renamed ad group comes back twice: put it together
    # again here, under the name it had last.
    groups, currencies = {}, set()
    for line in found:
        currencies.add(line["currency"])
        key = tuple(line[field] for field in identity)
        group = groups.setdefault(key, {"sums": nothing(), "line": line})
        for name in sums:
            group["sums"][name] += line[f"sum_{name}"] or 0
        if line["last_day"] > group["line"]["last_day"]:
            group["line"] = line

    mixed = with_money and len(currencies) > 1
    rows, totals = [], nothing()
    for group in groups.values():
        cells = {key: shown_value(group["line"], key) for key in dimensions}
        cells.update(metrics(group["sums"], shown, mixed))
        rows.append({key: cells[key] for key in shown})
        for name in SUMS:
            totals[name] += group["sums"][name]
    rows.sort(key=lambda row: [row[key].casefold() if isinstance(row[key], str) else row[key] for key in dimensions])

    totals = metrics(totals, shown, mixed)
    if mixed:
        for key in MONEY:
            totals.pop(key, None)
    currency = currencies.pop() if with_money and len(currencies) == 1 else None
    return Table(columns, rows, totals, currency, updated_at)


def service_headline(service, reports, day_from, day_to):
    """The numbers on a client's dashboard for one service: impressions, clicks and cost for
    these days, each one only if some report in `reports` (the reports this client may open)
    shares that column. So the dashboard never shows more than the reports do.

    The cost comes with its "currency"; it is left out when the rows mix currencies."""
    reports = [report for report in reports if report.service_id == service.pk]
    shared = {key for report in reports for key in (report.columns or ())}
    wanted = [key for key in ("impressions", "clicks", "cost") if key in shared]
    if not wanted:
        return {}

    # Placement numbers are the same impressions cut another way: used only when placement
    # reports are all this client has.
    only_placements = all(report.level == Report.PLACEMENT for report in reports)
    found = (
        (PlacementRow if only_placements else MetricRow)
        .objects.filter(campaign__service=service, day__gte=day_from, day__lte=day_to)
        .values("currency")
        .annotate(**{f"sum_{key}": Sum(key) for key in wanted})
    )
    lines = list(found)
    headline = {key: sum(line[f"sum_{key}"] or 0 for line in lines) for key in wanted}
    if "cost" in headline:
        if len(lines) > 1:
            del headline["cost"]
        else:
            headline["currency"] = lines[0]["currency"] if lines else ""
    return headline


def parse_day(text):
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def date_range(request_get, default_days):
    """The first and last day to show, from the page's address: ?range=today|7|30|90 (the
    buttons) or ?from=2026-11-01&to=2026-11-15 (Custom; without "to" it runs to today).
    Anything else, or dates that make no sense, gives the report's own default: the last
    `default_days` days."""
    today = timezone.localdate()
    choice = request_get.get("range", "")
    if choice == "today":
        return today, today
    if choice in ("7", "30", "90"):
        return today - timedelta(days=int(choice) - 1), today

    start = parse_day(request_get.get("from"))
    end = parse_day(request_get.get("to")) if request_get.get("to") else today
    if start and end and start <= end:
        return start, end
    return today - timedelta(days=max(default_days, 1) - 1), today
