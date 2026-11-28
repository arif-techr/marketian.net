"""
Reads a CSV export from Google Ads or Meta Ads Manager, and stores it.

Two steps, so the owner sees what a file holds before anything is stored:

    parsed = parse(file, platform)      # nothing is saved; parsed.errors says what is wrong
    save(source, parsed)                # replaces that source's rows for the days in the file

A file is either imported correctly or refused with a message that names the row. A cell we
can't read is never turned into a zero: that row is left out and reported.

One source per ad account and day: importing the same days again replaces them (no doubles),
and a CSV may not quietly overwrite days that an automatic source (the Google Ads script, the
Meta API) already brought. save() raises Refused for those, unless replace=True.
"""

import codecs
import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from .. import matching
from ..models import Campaign, DataSource, MetricRow, PlacementRow

# The headings of each platform's export and the field each one fills. Where two headings fill
# the same field, the one listed first wins. Any other column is kept as it came, in "extra".
HEADINGS = {
    DataSource.GOOGLE: [
        ("Day", "day"),
        ("Campaign", "campaign"),
        ("Campaign ID", "campaign_id"),
        ("Ad group", "ad_group"),
        ("Ad group ID", "ad_group_id"),
        ("Ad ID", "ad_id"),
        ("Ad name", "ad"),
        ("Final URL", "final_url"),
        ("Impr.", "impressions"),
        ("Clicks", "clicks"),
        ("Cost", "cost"),
        ("Conversions", "conversions"),
        ("Currency code", "currency"),
        ("Placement", "placement"),
    ],
    DataSource.META: [
        ("Day", "day"),
        ("Reporting starts", "day"),
        ("Reporting ends", "day_end"),
        ("Campaign name", "campaign"),
        ("Campaign ID", "campaign_id"),
        ("Ad set name", "ad_group"),
        ("Ad set ID", "ad_group_id"),
        ("Ad name", "ad"),
        ("Ad ID", "ad_id"),
        ("Website URL", "final_url"),
        ("Link", "final_url"),
        ("Impressions", "impressions"),
        ("Link clicks", "clicks"),
        ("Clicks (all)", "clicks"),
        ("Amount spent", "cost"),  # in the file: "Amount spent (BDT)", which also gives the currency
        ("Results", "conversions"),
        ("Placement", "placement"),
    ],
}
AMOUNT_SPENT = re.compile(r"(amount spent) \(([a-z]{3})\)")
# The columns that say what an ad shows: "Headline 1", "Description 2", "Long headline", Meta's
# "Body (ad settings)"... Their text becomes the ad's content, one line per kind (read_content).
# Not "Headline 1 position" and the like, which say where a text is pinned.
CONTENT = re.compile(
    r"(headlines?|long headlines?|descriptions?|body|primary text|title|business name|call to action(?: text)?"
    r"|ad type|image name|video name|preview link)(?: \d+)?(?: \(ad settings\))?"
)
CONTENT_MAX = 4000
# Said in the messages, so the owner knows what the file should look like.
HELP = {
    DataSource.GOOGLE: {
        "name": "Google Ads",
        "headings": "Day, Campaign, Impr., Clicks, Cost",
        "numbers": "Impr., Clicks or Cost",
        "day": "In Google Ads, add it with Segment → Time → Day before you download.",
    },
    DataSource.META: {
        "name": "Meta Ads Manager",
        "headings": "Day, Campaign name, Impressions, Link clicks, Amount spent (BDT)",
        "numbers": "Impressions, Link clicks or Amount spent",
        "day": "In Ads Manager, add it with Breakdown → Time → Day before you export.",
    },
}

DELIMITERS = (",", "\t", ";")
HEADINGS_WITHIN = 30  # exports start with a few lines of title before the headings
MAX_ERRORS = 50
DAY_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y")
NUMBER = re.compile(r"(\d{1,3}(,\d{3})+|\d+)(\.\d+)?")  # 1234 · 1,234 · 1,234.56
TOO_LARGE = Decimal(10) ** 10  # what the cost and conversions columns can hold
FOUR_PLACES = Decimal("0.0001")
SUMMED = ("impressions", "clicks", "cost", "conversions")
# How long each text may be in the database (core/models.py).
NAME, IDENT, URL = 500, 200, 2000
# Characters nobody sees that exports carry: the byte-order mark at the start of a file, and
# the non-breaking space some locales put inside numbers.
BOM, NBSP = chr(0xFEFF), chr(0xA0)


@dataclass
class Parsed:
    rows: list  # one dict per row to store, see read_row()
    errors: list  # plain sentences; one starting "Row N:" for each row left out
    day_from: date | None
    day_to: date | None


class Refused(Exception):
    """This file may not be saved as it is. The message says why, in words for the owner."""


class Problem(Exception):
    """One row can't be read. The message finishes the sentence "Row N: ..."."""


# --- reading the file ---------------------------------------------------------------


def read_text(file):
    """The file's text. Exports are UTF-8, with or without a byte-order mark; the "Excel .csv"
    of Google Ads is UTF-16."""
    data = file.read()
    if isinstance(data, str):
        return data.lstrip(BOM)
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")


def tidy(text):
    """A cell without the spaces around it; "--" (how Google Ads writes "nothing") is empty."""
    text = text.replace(NBSP, " ").replace(BOM, "").strip()
    return "" if text in ("--", "—", "-") else text


def heading_key(text):
    return " ".join(tidy(text).casefold().split())


def read_headings(cells, platform):
    """Which column fills which field: ({field: column number}, the currency named in the
    "Amount spent (BDT)" heading or "")."""
    known = {heading_key(heading): (order, field) for order, (heading, field) in enumerate(HEADINGS[platform])}
    best, currency = {}, ""
    for index, cell in enumerate(cells):
        key = heading_key(cell)
        spent = AMOUNT_SPENT.fullmatch(key)
        if spent and spent.group(1) in known:
            key, currency = spent.group(1), spent.group(2).upper()
        if key in known:
            order, field = known[key]
            if field not in best or order < best[field][0]:
                best[field] = (order, index)
    return {field: index for field, (_, index) in best.items()}, currency


def find_table(text, platform):
    """The lines of the file as (line number, cells), and where the headings are. Tries a comma,
    a tab and a semicolon between the columns, and skips the title lines above the headings."""
    for delimiter in DELIMITERS:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        lines = [(reader.line_num, cells) for cells in reader]
        for position, (_, cells) in enumerate(lines[:HEADINGS_WITHIN]):
            if len(read_headings(cells, platform)[0]) >= 2:
                return lines, position
    return None, None


def read_day(text):
    for layout in DAY_FORMATS:
        try:
            return datetime.strptime(text, layout).date()
        except ValueError:
            pass
    return None


def read_number(text, heading, whole=False):
    """A number as the exports write it: "1,234" is one thousand two hundred and thirty-four,
    an empty cell is zero. Anything else is a Problem, not a guess."""
    compact = text.replace(" ", "")
    if not compact:
        return 0 if whole else Decimal(0)
    if not NUMBER.fullmatch(compact):
        raise Problem(f"“{text}” in the {heading} column is not a number we can read (use 1234.56 or 1,234.56).")
    value = Decimal(compact.replace(",", ""))
    if value >= TOO_LARGE:
        raise Problem(f"“{text}” in the {heading} column is too large.")
    if whole:
        if value != value.to_integral_value():
            raise Problem(f"“{text}” in the {heading} column should be a whole number.")
        return int(value)
    return value.quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def failed(message):
    return Parsed([], [message], None, None)


def content_columns(extras):
    """Of the columns we keep as they came, the ones that hold an ad's text: [(index, label)],
    the label without its number ("Headline 2" → "Headline")."""
    found = []
    for index, heading in extras.items():
        if CONTENT.fullmatch(heading_key(heading)):
            found.append((index, re.sub(r" \d+(?= \(|$)", "", heading)))
    return found


def read_content(cells, columns):
    """What the ad shows, from one line of the file: "Headline: A | B" then "Description: C"..."""
    texts = {}
    for index, label in columns:
        value = tidy(cells[index]) if index < len(cells) else ""
        if value and value not in texts.setdefault(label, []):
            texts[label].append(value)
    return "\n".join(f"{label}: {' | '.join(values)}" for label, values in texts.items() if values)[:CONTENT_MAX]


def add_up(rows, key):
    """Rows about the same thing on the same day (a file split by device or network has several)
    become one row, their numbers added. The rows given are left as they are."""
    merged = {}
    for row in rows:
        same = key(row)
        if same not in merged:
            merged[same] = dict(row)
        else:
            for name in SUMMED:
                merged[same][name] += row[name]
    return list(merged.values())


def parse(file, platform):
    """Reads an export without saving anything. `platform` is DataSource.GOOGLE or DataSource.META.

    Each row is a dict: day, campaign_id, campaign, ad_group_id, ad_group, ad_id, ad, final_url,
    impressions, clicks, cost, conversions, currency, extra, and "placement" when the file has a
    Placement column (such a file fills the placement rows, not the ad rows)."""
    if platform not in HEADINGS:
        raise ValueError(f"Unknown platform: {platform!r}")
    words = HELP[platform]

    try:
        text = read_text(file)
        lines, position = find_table(text, platform)
    except (UnicodeDecodeError, csv.Error):
        return failed("This file can't be read as text. Save or export it as CSV (UTF-8) and try again.")
    if not text.strip():
        return failed("This file is empty.")
    if lines is None:
        return failed(
            f"We couldn't find the column headings in this file. A {words['name']} export has headings like: {words['headings']}."
        )

    heading_line = lines[position][1]
    columns, heading_currency = read_headings(heading_line, platform)
    if "day" not in columns:
        return failed(f"This file has no day column, so its numbers can't be put on the right days. {words['day']}")
    if "campaign" not in columns and "campaign_id" not in columns:
        return failed(f"This file has no campaign column. A {words['name']} export has headings like: {words['headings']}.")
    if not any(name in columns for name in ("impressions", "clicks", "cost")):
        return failed(f"This file has no numbers we know: it needs at least one of {words['numbers']}.")

    labels = {field: tidy(heading_line[index]) for field, index in columns.items()}
    extras = {index: tidy(cell) for index, cell in enumerate(heading_line) if index not in columns.values() and tidy(cell)}
    ad_text = content_columns(extras)
    # "Reporting starts" is only the day when the file has no Day column of its own.
    day_is_a_range = heading_key(labels["day"]) == "reporting starts" and "day_end" in columns

    def read_row(cells):
        def cell(field):
            index = columns.get(field)
            return tidy(cells[index]) if index is not None and index < len(cells) else ""

        day = read_day(cell("day"))
        if day is None:
            raise Problem(f"we couldn't read the date “{cell('day')}”. Dates must look like 2026-11-27.")
        if day_is_a_range and cell("day_end") and read_day(cell("day_end")) != day:
            raise Problem(
                f"it covers more than one day ({cell('day')} to {cell('day_end')}). {words['day']}"
            )
        if not cell("campaign") and not cell("campaign_id"):
            raise Problem("it has no campaign.")

        currency = cell("currency").upper()
        row = {
            "day": day,
            "campaign_id": cell("campaign_id")[:IDENT],
            "campaign": cell("campaign")[:NAME],
            # Without an id, the name is what tells one ad group or ad from another.
            "ad_group_id": (cell("ad_group_id") or cell("ad_group"))[:IDENT],
            "ad_group": cell("ad_group")[:NAME],
            "ad_id": (cell("ad_id") or cell("ad"))[:IDENT],
            "ad": cell("ad")[:NAME],
            "final_url": cell("final_url")[:URL],
            "content": read_content(cells, ad_text),
            "impressions": read_number(cell("impressions"), labels.get("impressions"), whole=True),
            "clicks": read_number(cell("clicks"), labels.get("clicks"), whole=True),
            "cost": read_number(cell("cost"), labels.get("cost")),
            "conversions": read_number(cell("conversions"), labels.get("conversions")),
            "currency": currency if re.fullmatch(r"[A-Z]{3}", currency) else heading_currency,
            "extra": {name: tidy(cells[index]) for index, name in extras.items() if index < len(cells) and tidy(cells[index])},
        }
        if "placement" in columns:
            row["placement"] = cell("placement")[:IDENT]
        return row

    def is_a_total(cells):
        """A totals or summary line: Google Ads writes "Total: ..." in the first column, Meta
        leaves the day and the campaign empty. (A campaign called "Total Fitness" has a day.)"""
        index = columns["day"]
        day = tidy(cells[index]) if index < len(cells) else ""
        first = next((tidy(cell) for cell in cells if tidy(cell)), "")
        if first.casefold().startswith("total") and (not day or day.casefold().startswith("total")):
            return True
        named = any(tidy(cells[columns[field]]) for field in ("campaign", "campaign_id") if field in columns and columns[field] < len(cells))
        return not day and not named

    rows, errors, left_out = [], [], 0
    for number, cells in lines[position + 1:]:
        if not any(tidy(cell) for cell in cells) or is_a_total(cells):
            continue
        try:
            rows.append(read_row(cells))
        except Problem as problem:
            left_out += 1
            if left_out <= MAX_ERRORS:
                errors.append(f"Row {number}: {problem}")
    if left_out > MAX_ERRORS:
        errors.append(f"…and {left_out - MAX_ERRORS} more rows with problems.")

    rows = add_up(rows, lambda row: (row["day"], row["campaign_id"] or row["campaign"], row["ad_group_id"], row["ad_id"], row.get("placement")))
    if not rows and not errors:
        errors.append("This file has no rows under its headings.")
    days = [row["day"] for row in rows]
    return Parsed(rows, errors, min(days, default=None), max(days, default=None))


# --- storing it ---------------------------------------------------------------------


def say_days(days):
    said = [f"{day.day} {day:%b %Y}" for day in days[:5]]
    return ", ".join(said) + (f" and {len(days) - 5} more" if len(days) > 5 else "")


def find_campaigns(source, rows):
    """The Campaign of each row (by position), made if it is new, renamed if the file knows a
    newer name. A row without a campaign id is matched by name."""
    known = {campaign.external_id: campaign for campaign in Campaign.objects.filter(source=source)}
    by_name = {}
    for campaign in known.values():
        by_name.setdefault(campaign.name, campaign)

    found = {}
    for position in sorted(range(len(rows)), key=lambda position: rows[position]["day"]):  # the latest name wins
        row = rows[position]
        name = row["campaign"] or row["campaign_id"]
        if row["campaign_id"]:
            campaign = known.get(row["campaign_id"])
        else:
            campaign = by_name.get(name) or known.get(name[:IDENT])
        if campaign is None:
            campaign = Campaign.objects.create(source=source, external_id=row["campaign_id"] or name[:IDENT], name=name)
            known[campaign.external_id] = campaign
        elif row["campaign"] and campaign.name != row["campaign"]:
            campaign.name = row["campaign"]
            campaign.save(update_fields=["name"])
        by_name.setdefault(name, campaign)
        found[position] = campaign
    return found


@transaction.atomic
def save(source, parsed, replace=False):
    """Stores the rows of a parsed file (or of a feed) for this source, and returns how many.

    The source's rows for the days in the file are replaced, so the same file twice changes
    nothing. Then the match rules run over the campaigns in the file.

    One source per ad account and day. An automatic source owns its days: an upload for days it
    already has is Refused, unless the owner chose to replace those days (replace=True). And
    when an automatic source brings a day, an earlier upload of that day goes.

    The rows of one Parsed are all of one kind: placement rows (each has a "placement") or ad
    rows (none has). The two kinds are stored, replaced and protected apart from each other."""
    rows = parsed.rows
    if not rows:
        return 0
    placements = "placement" in rows[0]
    model = PlacementRow if placements else MetricRow
    days = sorted({row["day"] for row in rows})

    same_account = DataSource.objects.none()
    if source.account_id:
        same_account = DataSource.objects.filter(platform=source.platform, account_id=source.account_id).exclude(pk=source.pk)
    if not source.is_automatic and not replace:
        automatic = same_account.filter(method__in=DataSource.AUTOMATIC)
        taken = sorted(set(model.objects.filter(campaign__source__in=automatic, day__in=days).values_list("day", flat=True)))
        if taken:
            raise Refused(
                f"{source.get_platform_display()} account {source.account_id} already gets its numbers automatically for "
                f"{len(taken)} of the days in this file ({say_days(taken)}). "
                "To use this file for those days instead, choose “replace these days”."
            )
    model.objects.filter(campaign__source__in=same_account, day__in=days).delete()
    model.objects.filter(campaign__source=source, day__in=days).delete()

    # Each row with its Campaign ("owner"). Two rows can turn out to be about the same campaign
    # only now (one had its id, one only its name), so they are added up once more.
    campaigns = find_campaigns(source, rows)
    ready = [dict(row, owner=campaigns[position], currency=row["currency"] or source.currency) for position, row in enumerate(rows)]
    if placements:
        ready = add_up(ready, lambda row: (row["owner"].pk, row["day"], row["placement"]))
        stored = [
            PlacementRow(
                campaign=row["owner"], day=row["day"], placement=row["placement"], impressions=row["impressions"],
                clicks=row["clicks"], cost=row["cost"], currency=row["currency"],
            )
            for row in ready
        ]
    else:
        ready = add_up(ready, lambda row: (row["owner"].pk, row["day"], row["ad_group_id"], row["ad_id"]))
        stored = [
            MetricRow(
                campaign=row["owner"], day=row["day"], ad_group_id=row["ad_group_id"], ad_group_name=row["ad_group"],
                ad_id=row["ad_id"], ad_name=row["ad"], final_url=row["final_url"], content=row.get("content", ""),
                impressions=row["impressions"],
                clicks=row["clicks"], cost=row["cost"], conversions=row["conversions"], currency=row["currency"],
                extra=row["extra"],
            )
            for row in ready
        ]
    model.objects.bulk_create(stored, batch_size=1000)

    # A source that doesn't know its currency yet learns it from the file.
    in_file = {row["currency"] for row in rows if row["currency"]}
    if not source.currency and len(in_file) == 1:
        source.currency = in_file.pop()
    source.last_sync_at, source.last_error = timezone.now(), ""
    source.save(update_fields=["currency", "last_sync_at", "last_error"])

    matching.apply_rules(set(campaigns.values()))
    return len(stored)
