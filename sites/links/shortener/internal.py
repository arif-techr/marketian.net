"""
Numbers for Marketian Analytics (sites/analytics), which shows a client the clicks on the short
links used in their ads as they happen.

One address, read only, opened with a shared key (INTERNAL_API_KEY in both sites' .env). Analytics
asks for it over the private Docker network; the proxy answers 404 for /internal/ from outside.
Without a key in .env the address does not exist.

Only links owned by the accounts in ANALYTICS_LINK_OWNERS (default: ADMIN_EMAILS) are answered:
Links is open to everyone, and somebody else's link must never land in a client's report because
a short name was typed wrong.
"""
import hmac
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.db.models import Count, Max, Q
from django.db.models.functions import TruncDate
from django.http import Http404, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from .models import Click, Link

MAX_LINKS = 100
MAX_DAYS = 366


def has_key(request):
    key = settings.INTERNAL_API_KEY
    scheme, _, given = request.headers.get("Authorization", "").partition(" ")
    return bool(key) and scheme.lower() == "bearer" and hmac.compare_digest(given.strip().encode(), key.encode())


def read_day(text, default):
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return default


def start_of(day):
    return timezone.make_aware(datetime.combine(day, time.min))


@require_GET
def link_stats(request):
    """GET /internal/link-stats/?slug=a&slug=b&from=2026-11-01&to=2026-11-28

    For each short link: its clicks in those days (both included, default the last 30), today,
    in the last hour and the last 5 minutes, when it was last clicked, and the days one by one.
    Names that don't exist, or belong to someone else, come back under "missing"."""
    if not has_key(request):
        raise Http404  # no hint that anything lives here

    now, today = timezone.now(), timezone.localdate()
    day_to = read_day(request.GET.get("to"), today)
    day_from = read_day(request.GET.get("from"), day_to - timedelta(days=29))
    if day_from > day_to or (day_to - day_from).days >= MAX_DAYS:
        day_from = day_to - timedelta(days=29)
    first, after = start_of(day_from), start_of(day_to + timedelta(days=1))

    asked = list(dict.fromkeys(slug.strip().lower() for slug in request.GET.getlist("slug") if slug.strip()))[:MAX_LINKS]
    owners = settings.ANALYTICS_LINK_OWNERS or settings.ADMIN_EMAILS
    found = {
        link.slug: link
        for link in Link.objects.filter(slug__in=asked).select_related("owner")
        if (link.owner.email or "").lower() in owners
    }

    in_range = Q(at__gte=first, at__lt=after)
    counts = {
        line["link_id"]: line
        for line in Click.objects.filter(link__in=found.values()).values("link_id").annotate(
            clicks=Count("id", filter=in_range),
            unique=Count("visitor", filter=in_range, distinct=True),
            today=Count("id", filter=Q(at__gte=start_of(today))),
            last_hour=Count("id", filter=Q(at__gte=now - timedelta(hours=1))),
            last_5_minutes=Count("id", filter=Q(at__gte=now - timedelta(minutes=5))),
            last_click_at=Max("at"),
        )
    }
    per_day = {}
    days = (
        Click.objects.filter(in_range, link__in=found.values())
        .annotate(day=TruncDate("at")).values("link_id", "day").annotate(clicks=Count("id")).order_by("day")
    )
    for line in days:
        per_day.setdefault(line["link_id"], []).append({"day": line["day"].isoformat(), "clicks": line["clicks"]})

    links = []
    for slug in asked:
        link = found.get(slug)
        if link is None:
            continue
        numbers = counts.get(link.pk, {})
        last = numbers.get("last_click_at")
        links.append({
            "slug": link.slug,
            "title": link.label,
            "destination": link.destination,
            "is_active": link.is_active and not link.is_expired,
            "clicks": numbers.get("clicks", 0),
            "unique": numbers.get("unique", 0),
            "today": numbers.get("today", 0),
            "last_hour": numbers.get("last_hour", 0),
            "last_5_minutes": numbers.get("last_5_minutes", 0),
            "all_time": link.clicks,
            "last_click_at": last.isoformat() if last else None,
            "days": per_day.get(link.pk, []),
        })

    response = JsonResponse({
        "now": now.isoformat(), "from": day_from.isoformat(), "to": day_to.isoformat(),
        "links": links, "missing": [slug for slug in asked if slug not in found],
    })
    response["Cache-Control"] = "no-store"
    return response
