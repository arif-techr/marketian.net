"""
The Google Ads feed.

- source_feed: the page of one data source where the owner makes the feed's key and copies the
  script to paste into Google Ads. The key is shown on that one answer and never again.
- google_ads_ingest: where the script posts. Not a page and not staff-only: it is opened by the
  feed's key, takes numbers in and never gives any out.
"""

import io
import json
import time
import zipfile

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import RequestDataTooBig
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core.importers import csv_import, google_ads
from core.importers.csv_import import Refused
from core.models import DataSource

from .base import staff_required

INGEST_PATH = "/ingest/google-ads/"
CSV_PATH = "/ingest/csv/"
POSTS_PER_HOUR = 60
DAYS_SENT = 7  # each run sends the last week again: Google revises recent days


@staff_required
def source_feed(request, source_id):
    source = get_object_or_404(DataSource, pk=source_id)
    plugin = source.method == DataSource.PLUGIN
    fits = plugin or (source.platform == DataSource.GOOGLE and source.method == DataSource.SCRIPT)
    context = {
        "source": source,
        "fits": fits,
        "plugin": plugin,
        "csv_address": request.build_absolute_uri(CSV_PATH),
        "has_key": bool(source.token_hash),
        "campaign_count": source.campaigns.count(),
        "host": request.get_host(),
        # Google's servers run the script: they can't reach a site on someone's own computer.
        "local_only": request.get_host().split(":")[0].endswith(("localhost", ".local", ".test")),
    }
    if request.method == "POST":
        if not fits:
            messages.error(request, "Set this data source to “Google Ads script” or “Browser plugin” first.")
            return redirect("source_feed", source_id=source.pk)
        key, source.token_hash = google_ads.new_key()
        source.save(update_fields=["token_hash"])
        if plugin:
            context.update(has_key=True, new_key=key)
            response = render(request, "backoffice/source_plugin.html", context)
            add_never_cache_headers(response)
            return response
        # json.dumps writes each value as a quoted JavaScript string.
        context.update(has_key=True, script=render_to_string("backoffice/google_ads_script.js.txt", {
            "endpoint": json.dumps(request.build_absolute_uri(INGEST_PATH)), "account_id": json.dumps(source.account_id),
            "key": json.dumps(key), "days": DAYS_SENT,
        }))
    response = render(request, "backoffice/source_plugin.html" if plugin else "backoffice/source_feed.html", context)
    add_never_cache_headers(response)  # the page may hold the key
    return response


def answer(status, message=None, **more):
    return JsonResponse({"ok": status == 200} | ({"error": message} if message else {}) | more, status=status)


def too_many(source):
    """True when this feed has already posted 60 times in the last hour. Counts this post."""
    key, now = f"google-ads-posts-{source.pk}", time.time()
    recent = [moment for moment in cache.get(key, []) if moment > now - 3600]
    if len(recent) >= POSTS_PER_HOUR:
        return True
    cache.set(key, recent + [now], 3600)
    return False


@csrf_exempt
@require_POST
def google_ads_ingest(request):
    scheme, _, key = request.headers.get("Authorization", "").partition(" ")
    source = google_ads.source_for(key.strip()) if scheme.lower() == "bearer" else None
    if source is None:
        return answer(401)  # no detail: a wrong key learns nothing
    if too_many(source):
        return answer(429, "Too many posts in an hour. The script should run once an hour.")

    try:
        if int(request.headers.get("Content-Length") or 0) > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            raise RequestDataTooBig
        body = request.body
    except (RequestDataTooBig, ValueError):
        return answer(413, "The post is too large. Send fewer days at a time.")

    try:
        data = json.loads(body)
    except ValueError:
        return answer(400, "The post is not JSON.")
    try:
        if not isinstance(data, dict) or google_ads.digits(data.get("account_id")) != google_ads.digits(source.account_id):
            raise google_ads.Rejected(f"This key belongs to Google Ads account {source.account_id}, not to the account that sent this.")
        days, rows, placements = google_ads.read(data, timezone.localdate())
        stored_rows, stored_placements = google_ads.store(source, days, rows, placements)
    except (google_ads.Rejected, Refused) as problem:
        source.last_error = str(problem)[:1000]
        source.save(update_fields=["last_error"])
        return answer(400, str(problem))

    # save() marks the time when rows arrive; a post with none is still a good run.
    source.last_sync_at, source.last_error = timezone.now(), ""
    # A history post says how far back the script has come, also when those days were empty.
    if data.get("history") is True and days and (source.history_through is None or days[0] < source.history_through):
        source.history_through = days[0]
    source.save(update_fields=["last_sync_at", "last_error", "history_through"])
    # The one thing told back: where the history stands, so the next run goes on from there.
    through = source.history_through.isoformat() if source.history_through else None
    return answer(200, rows=stored_rows, placements=stored_placements, history_through=through)


@csrf_exempt
@require_POST
def csv_ingest(request):
    """Where the browser plugin posts: the text of a report as CSV (a file exported from the ad
    platform, or the table the plugin read), opened by the key of a "Browser plugin" data source.
    It goes through the same reader as a file uploaded in the back office."""
    scheme, _, key = request.headers.get("Authorization", "").partition(" ")
    source = google_ads.feed_source_for(key.strip()) if scheme.lower() == "bearer" else None
    if source is None:
        return answer(401)
    if too_many(source):
        return answer(429, "Too many posts in an hour.")
    try:
        if int(request.headers.get("Content-Length") or 0) > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            raise RequestDataTooBig
        body = request.body
    except (RequestDataTooBig, ValueError):
        return answer(413, "The file is too large (5 MB at most). Send fewer days at a time.")

    try:
        parsed = csv_import.parse(io.BytesIO(body), source.platform)
    except (UnicodeDecodeError, ValueError):
        return answer(400, "This is not a CSV file we can read.")
    if not parsed.rows:
        problem = parsed.errors[0] if parsed.errors else "This file has no rows."
        source.last_error = problem[:1000]
        source.save(update_fields=["last_error"])
        return answer(400, problem, errors=parsed.errors[:10])
    try:
        stored = csv_import.save(source, parsed)
    except Refused as problem:
        source.last_error = str(problem)[:1000]
        source.save(update_fields=["last_error"])
        return answer(400, str(problem))
    return answer(
        200, rows=stored, left_out=len(parsed.errors), errors=parsed.errors[:10],
        day_from=parsed.day_from.isoformat(), day_to=parsed.day_to.isoformat(),
    )


# The files of the Chrome extension, as they are zipped for download (test.js stays out).
EXTENSION_DIR = settings.BASE_DIR / "extension"
EXTENSION_FILES = ("manifest.json", "popup.html", "popup.js", "lib.js", "reader.js", "README.md")


@staff_required
def extension_download(request):
    """The Marketian Ads Sender extension as a zip file, to unpack and load in Chrome."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in EXTENSION_FILES:
            archive.write(EXTENSION_DIR / name, f"marketian-ads-sender/{name}")
    response = HttpResponse(packed.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="marketian-ads-sender.zip"'
    return response
