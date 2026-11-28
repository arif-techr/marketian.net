"""
The columns a report can show. The owner ticks some of them per report (Report.columns holds
the keys); core/tables.py builds the client's table from the ticked ones only.

A "dimension" says what a row is about (the campaign, the day...); a "metric" is a number.
Each column exists at some report levels only: a campaign-level report has no "ad" column.
"""

from dataclasses import dataclass

from .models import Report

DIMENSION, METRIC = "dimension", "metric"
EVERY_LEVEL = (Report.CAMPAIGN, Report.AD_GROUP, Report.AD, Report.PLACEMENT)


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: str  # "dimension" or "metric"
    levels: tuple


# In the order they are shown, left to right.
COLUMNS = {
    column.key: column
    for column in (
        Column("day", "Date", DIMENSION, EVERY_LEVEL),
        Column("campaign", "Campaign", DIMENSION, EVERY_LEVEL),
        Column("ad_group", "Ad group / ad set", DIMENSION, (Report.AD_GROUP, Report.AD)),
        Column("ad", "Ad", DIMENSION, (Report.AD,)),
        # The ad's own text (headlines, descriptions). Only an ad-level file or feed carries it.
        Column("content", "Content", DIMENSION, (Report.AD,)),
        Column("final_url", "Link", DIMENSION, (Report.AD,)),
        Column("placement", "Placement", DIMENSION, (Report.PLACEMENT,)),
        Column("impressions", "Impressions", METRIC, EVERY_LEVEL),
        Column("clicks", "Clicks", METRIC, EVERY_LEVEL),
        Column("ctr", "CTR", METRIC, EVERY_LEVEL),
        Column("cost", "Cost", METRIC, EVERY_LEVEL),
        Column("cpc", "CPC", METRIC, EVERY_LEVEL),
        # Placement rows carry no conversions.
        Column("conversions", "Conversions", METRIC, (Report.CAMPAIGN, Report.AD_GROUP, Report.AD)),
    )
}


def columns_for(level):
    """The columns a report of this level can show, in order."""
    return [column for column in COLUMNS.values() if level in column.levels]
