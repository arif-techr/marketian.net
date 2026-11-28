"""
Live clicks: the numbers of the short links (links.marketian.net) used in a client's ads, asked
from the Links site at the moment a page is shown. Nothing is copied or stored here, so what a
client sees is seconds old, not hours.

Links answers one read-only address, opened with a key both sites share (LINKS_INTERNAL_KEY here,
INTERNAL_API_KEY there), over the private Docker network. It only answers for links owned by the
Marketian team's own accounts (see sites/links/shortener/internal.py).
"""

import hashlib
import json
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.core.cache import cache

TIMEOUT = 4  # seconds: a page must not hang on Links
KEEP = 3  # seconds an answer is reused, so many open pages are one question to Links
MAX_SLUGS = 100


class Unavailable(Exception):
    """Links did not answer (switched off, unreachable, wrong key). The message is for staff."""


def configured():
    return bool(settings.LINKS_INTERNAL_KEY and settings.LINKS_INTERNAL_URL)


def public_address(slug):
    """The short link as people click it."""
    return f"{settings.LINKS_PUBLIC_URL}/{slug}"


def clean_slug(text):
    """A short name as typed or pasted: "https://links.marketian.net/Eid-Sale" → "eid-sale"."""
    text = (text or "").strip()
    if "/" in text:
        text = urlsplit(text if "://" in text else f"https://{text}").path
    return text.strip("/").split("/")[-1].lower()


def get(address, headers):
    """The one place that talks to Links (tests replace it). Returns the answer's text."""
    request = urllib.request.Request(address, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 (our own fixed address)
        return response.read().decode("utf-8")


def fetch(slugs, day_from, day_to):
    """The numbers of these short links for these days (both included):

        {"links": {slug: {...}}, "missing": [slugs Links doesn't answer for], "now": datetime}

    Each link: title, destination, is_active, clicks and unique (in the days), today, last_hour,
    last_5_minutes, all_time, last_click_at (datetime or None), days [{"day", "clicks"}].
    Raises Unavailable when Links can't be asked."""
    slugs = sorted({slug for slug in slugs if slug})[:MAX_SLUGS]
    if not slugs:
        return {"links": {}, "missing": [], "now": None}
    if not configured():
        raise Unavailable("Live clicks are not switched on: LINKS_INTERNAL_KEY is not set.")

    query = urlencode([("slug", slug) for slug in slugs] + [("from", day_from.isoformat()), ("to", day_to.isoformat())])
    key = "live-links-" + hashlib.sha256(query.encode()).hexdigest()  # the same in every worker
    data = cache.get(key)
    if data is None:
        headers = {
            "Authorization": f"Bearer {settings.LINKS_INTERNAL_KEY}",
            # Links only answers its own host name, and (when live) only what arrived over HTTPS.
            "Host": settings.LINKS_HOST,
            "X-Forwarded-Proto": "https",
        }
        try:
            data = json.loads(get(f"{settings.LINKS_INTERNAL_URL}/internal/link-stats/?{query}", headers))
        except urllib.error.HTTPError as problem:
            raise Unavailable(f"Links answered {problem.code}. Check that both sites have the same key.") from problem
        except (OSError, ValueError) as problem:
            raise Unavailable("Links can't be reached right now.") from problem
        cache.set(key, data, KEEP)

    links = {}
    for link in data.get("links", []):
        last = link.get("last_click_at")
        links[link["slug"]] = {**link, "last_click_at": datetime.fromisoformat(last) if last else None}
    now = data.get("now")
    return {"links": links, "missing": list(data.get("missing", [])), "now": datetime.fromisoformat(now) if now else None}
