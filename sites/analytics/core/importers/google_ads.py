"""
The Google Ads feed: a script inside the owner's own Google Ads account posts its numbers here
every hour (templates/backoffice/google_ads_script.js.txt). No developer token is needed for that.

A feed belongs to one data source (one ad account) and is opened with a key. Only the key's
SHA-256 is stored, so the key itself can be shown once and never again. Each post carries whole
days; csv_import.save() replaces those days, so posting the same day again changes nothing.
"""

import hashlib
import re
import secrets
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction

from core.models import DataSource, MetricRow, PlacementRow

from .csv_import import CONTENT_MAX, IDENT, NAME, URL, Parsed, save

KEY_PREFIX = "gads_"
MAX_ROWS = 20000  # ad rows plus placement rows in one post
MAX_DAYS = 31
MICROS = Decimal(1_000_000)


class Rejected(Exception):
    """The post can't be stored. The message goes back to the script, which logs it."""


def new_key():
    """A new key and what to store for it: (key, hash)."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    return key, hash_key(key)


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def source_for(key):
    """The data source this key opens, or None. Looked up by the key's hash."""
    if not key or not key.startswith(KEY_PREFIX) or len(key) > 200:
        return None
    return DataSource.objects.filter(platform=DataSource.GOOGLE, method=DataSource.SCRIPT, token_hash=hash_key(key)).first()


def feed_source_for(key):
    """The data source a browser plugin's key opens (either platform), or None."""
    if not key or not key.startswith(KEY_PREFIX) or len(key) > 200:
        return None
    return DataSource.objects.filter(method=DataSource.PLUGIN, token_hash=hash_key(key)).first()


def digits(account_id):
    """700-115-0766 and 7001150766 are the same account."""
    return re.sub(r"\D", "", str(account_id or ""))


def read_day(value, today, where):
    try:
        day = date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        day = None
    if day is None:
        raise Rejected(f"{where}: the day must look like 2026-11-27.")
    if day > today + timedelta(days=1):
        raise Rejected(f"{where}: {value} is in the future.")
    return day


def read_whole(value, where, name):
    """A count: 12 or "12" (Google sends large numbers as text). Never true/false, never 1.5."""
    if isinstance(value, bool) or value is None:
        value = None
    elif isinstance(value, int):
        pass
    elif isinstance(value, float) and value.is_integer():
        value = int(value)
    elif isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    else:
        value = None
    if value is None or value < 0 or value > 10**15:
        raise Rejected(f"{where}: {name} must be a whole number, zero or more.")
    return value


def read_decimal(value, where, name):
    try:
        number = None if isinstance(value, bool) or value is None else Decimal(str(value))
    except InvalidOperation:
        number = None
    if number is None or not number.is_finite() or number < 0 or number > 10**9:
        raise Rejected(f"{where}: {name} must be a number, zero or more.")
    return number.quantize(Decimal("0.0001"))


def read_text(value, limit):
    return str(value).strip()[:limit] if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def read_rows(items, today, currency, placements):
    if not isinstance(items, list):
        raise Rejected("The rows must be a list.")
    rows = []
    for number, item in enumerate(items, start=1):
        where = f"{'Placement' if placements else 'Row'} {number}"
        if not isinstance(item, dict):
            raise Rejected(f"{where}: not a row.")
        campaign_id, campaign = read_text(item.get("campaign_id"), IDENT), read_text(item.get("campaign"), NAME)
        if not campaign_id and not campaign:
            raise Rejected(f"{where}: it has no campaign.")
        row = {
            "day": read_day(item.get("day"), today, where),
            "campaign_id": campaign_id,
            "campaign": campaign,
            "impressions": read_whole(item.get("impressions", 0), where, "impressions"),
            "clicks": read_whole(item.get("clicks", 0), where, "clicks"),
            # Google counts money in millionths; kept exact.
            "cost": (Decimal(read_whole(item.get("cost_micros", 0), where, "cost_micros")) / MICROS).quantize(Decimal("0.0001")),
            "currency": currency,
        }
        if placements:
            row["placement"] = read_text(item.get("placement"), IDENT)
            if not row["placement"]:
                raise Rejected(f"{where}: it has no placement.")
        else:
            ad_group, ad = read_text(item.get("ad_group"), NAME), read_text(item.get("ad"), NAME)
            row.update(
                ad_group_id=read_text(item.get("ad_group_id"), IDENT) or ad_group[:IDENT], ad_group=ad_group,
                ad_id=read_text(item.get("ad_id"), IDENT) or ad[:IDENT], ad=ad,
                final_url=read_text(item.get("final_url"), URL),
                content=read_text(item.get("content"), CONTENT_MAX),
                conversions=read_decimal(item.get("conversions", 0), where, "conversions"),
                extra={},
            )
        rows.append(row)
    return rows


def read(data, today):
    """What one post holds: (the days it covers, its ad rows, its placement rows).

    "days" lists every day the post is about, also a day on which nothing ran: that is how a
    day's old numbers are cleared when Google later takes them back."""
    if not isinstance(data, dict):
        raise Rejected("The post must be one JSON object.")
    currency = read_text(data.get("currency"), 10).upper()
    if currency and not re.fullmatch(r"[A-Z]{3}", currency):
        raise Rejected("The currency must be three letters, for example BDT.")

    rows = read_rows(data.get("rows", []), today, currency, placements=False)
    placements = read_rows(data.get("placements", []), today, currency, placements=True)
    if len(rows) + len(placements) > MAX_ROWS:
        raise Rejected(f"Too many rows in one post (more than {MAX_ROWS}). Send fewer days at a time.")

    listed = data.get("days", [])
    if not isinstance(listed, list) or len(listed) > MAX_DAYS:
        raise Rejected(f"“days” must be a list of at most {MAX_DAYS} days.")
    days = {read_day(value, today, "days") for value in listed}
    days |= {row["day"] for row in rows} | {row["day"] for row in placements}
    if len(days) > MAX_DAYS:
        raise Rejected(f"One post can cover at most {MAX_DAYS} days.")
    return sorted(days), rows, placements


def as_parsed(rows):
    days = sorted({row["day"] for row in rows})
    return Parsed(rows=rows, errors=[], day_from=days[0] if days else None, day_to=days[-1] if days else None)


@transaction.atomic
def store(source, days, rows, placements):
    """Stores one post and returns (ad rows stored, placement rows stored)."""
    stored = save(source, as_parsed(rows)), save(source, as_parsed(placements))
    # A covered day that came without rows has none any more.
    for model, kept in ((MetricRow, rows), (PlacementRow, placements)):
        empty = set(days) - {row["day"] for row in kept}
        if empty:
            model.objects.filter(campaign__source=source, day__in=empty).delete()
    return stored
