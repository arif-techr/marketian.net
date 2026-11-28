"""
The pages of the client site. Every page behind the login loads its data through
portal.auth.reports_for / get_report_or_404 and core.tables (build_table, service_headline):
no view here reads the campaign rows itself, so a view cannot show another company's numbers
or a column the owner did not share.
"""

import csv
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.db.models import Max
from django.http import Http404, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import dateformat, timezone
from django.utils.cache import add_never_cache_headers
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from core import live
from core.columns import DIMENSION
from core.models import DataSource
from core.tables import build_table, date_range, service_headline

from . import auth

WRONG_DETAILS = "That email and password don't match. Check them and try again."
TOO_MANY = "Too many attempts. Try again in 15 minutes."

DASHBOARD_DAYS = 30
RANGES = [("today", "Today"), ("7", "7 days"), ("30", "30 days"), ("90", "90 days")]
HEADLINES = [("impressions", "Impressions"), ("clicks", "Clicks"), ("cost", "Cost")]
MONEY = ("cost", "cpc")
NOTHING = "—"

# What a new password must pass (Django's own validators; at least 10 characters).
PASSWORD_RULES = [
    password_validation.MinimumLengthValidator(min_length=10),
    password_validation.UserAttributeSimilarityValidator(user_attributes=("email", "name")),
    password_validation.CommonPasswordValidator(),
    password_validation.NumericPasswordValidator(),
]
NAME_LENGTH = 200


# --- Signing in and out -----------------------------------------------------------

def local_path(address):
    """`address` if it is a path on this site, else "": after signing in nobody is sent elsewhere."""
    address = (address or "").strip()
    if address.startswith("/") and url_has_allowed_host_and_scheme(address, allowed_hosts=None):
        return address
    return ""


@never_cache
def login(request):
    """Email and password, given to the client by the owner. One message for every kind of
    wrong details, so the page never tells which emails have an account. After 5 wrong
    passwords in 15 minutes (for one email from one address) even the right one is refused."""
    if auth.current_user(request):
        return redirect("home")
    next_page = local_path(request.POST.get("next") or request.GET.get("next"))
    error, email = "", ""
    if request.method == "POST":
        email = request.POST.get("email", "").strip()
        if auth.is_locked(request, email):
            error = TOO_MANY
        else:
            user = auth.authenticate(email, request.POST.get("password", ""))
            if user is None:
                auth.note_failure(request, email)
                error = WRONG_DETAILS
            else:
                auth.clear_failures(request, email)
                auth.login(request, user)
                return redirect(next_page or "home")
    return render(request, "portal/login.html", {"error": error, "email": email, "next": next_page})


def logout(request):
    """Signs out when the button is pressed (a form post). A plain link here does nothing, so
    another site cannot sign a client out with an image or a link."""
    if request.method == "POST":
        auth.logout(request)
        return redirect("login")
    return redirect("home")


# --- What every page needs --------------------------------------------------------

def page(request, template, context, reports=None):
    """Renders a page behind the login with what the layout shows on every page: the client,
    their company and one sidebar link per service they can see (to its first report)."""
    user = request.client_user
    if reports is None:
        reports = [] if user.must_change_password else list(auth.reports_for(user))
    here = context.get("report")
    services = {}
    for report in reports:
        services.setdefault(report.service_id, {
            "title": report.service.title,
            "address": reverse("report", args=[report.slug]),
            "active": bool(here and here.service_id == report.service_id),
        })
    menu = sorted(services.values(), key=lambda entry: entry["title"].casefold())
    has_live = not user.must_change_password and auth.live_links_for(user).exists()
    return render(request, template, {"client": user, "company": user.company, "menu": menu, "has_live": has_live, **context})


def chosen_range(request, default_days):
    """The days to show, the query that says so in links (empty for the page's own default),
    and the date-range buttons."""
    day_from, day_to = date_range(request.GET, default_days)
    choice = request.GET.get("range", "")
    if choice in dict(RANGES):
        query, active = {"range": choice}, choice
    elif (day_from, day_to) != date_range(QueryDict(""), default_days):
        query, active = {"from": day_from.isoformat(), "to": day_to.isoformat()}, "custom"
    else:
        days = (day_to - day_from).days + 1
        query, active = {}, {1: "today", 7: "7", 30: "30", 90: "90"}.get(days, "")
    return day_from, day_to, query, active


def range_buttons(active, keep):
    """The Today / 7 / 30 / 90 days buttons. `keep` is what else stays in the address (the sort order)."""
    return [
        {"label": label, "address": "?" + urlencode({"range": key, **keep}), "active": key == active}
        for key, label in RANGES
    ]


def day_text(day):
    return dateformat.format(day, "j M Y")


def range_text(day_from, day_to):
    if day_from == day_to:
        return day_text(day_from)
    return f"{day_text(day_from)} to {day_text(day_to)}"


def moment_text(moment):
    return dateformat.format(timezone.localtime(moment), "j M Y, H:i") if moment else ""


# --- How numbers are written ------------------------------------------------------

def whole(value):
    return f"{value:,}"


def money(value):
    return f"{value:,.2f}"


def trimmed(value):
    """Up to two decimals, none when they are zeros: 12, 2.5, 1,234.25."""
    return f"{Decimal(value):,.2f}".rstrip("0").rstrip(".")


def percent(value):
    return f"{value * 100:,.2f}%"


SHOWN = {"impressions": whole, "clicks": whole, "ctr": percent, "cost": money, "cpc": money, "conversions": trimmed}


def cell(column, value, currency):
    """One table cell of the report page: its text, whether it is a number, the currency code
    to put beside it, and for a link the address (only a real web address becomes a link)."""
    shown = {"text": NOTHING, "number": column.kind != DIMENSION, "unit": "", "link": "", "long": column.key == "content"}
    if value is None or value == "":
        return shown
    if column.kind != DIMENSION:
        shown["text"] = SHOWN[column.key](value)
        if column.key in MONEY:
            shown["unit"] = currency or ""
    elif column.key == "day":
        shown["text"] = day_text(value)
    else:
        shown["text"] = str(value)
        if column.key == "final_url" and shown["text"].lower().startswith(("https://", "http://")):
            shown["link"] = shown["text"]
    return shown


# --- Dashboard --------------------------------------------------------------------

def last_updated(service):
    """When numbers of this service last arrived (the same moment its reports show)."""
    return DataSource.objects.filter(campaigns__service=service).aggregate(latest=Max("last_sync_at"))["latest"]


@auth.client_required
@require_safe
def home(request):
    """The dashboard: the headline numbers of each service the client can see, for the chosen
    days. A number is there only if a report the client may open shares that column."""
    reports = list(auth.reports_for(request.client_user))
    day_from, day_to, query, active = chosen_range(request, DASHBOARD_DAYS)

    by_service = {}
    for report in reports:
        by_service.setdefault(report.service_id, (report.service, []))[1].append(report)
    lines = []
    for service, its_reports in sorted(by_service.values(), key=lambda pair: pair[0].title.casefold()):
        headline = service_headline(service, reports, day_from, day_to)
        lines.append({"service": service, "reports": its_reports, "headline": headline, "updated": moment_text(last_updated(service))})

    shared = [(key, label) for key, label in HEADLINES if any(key in line["headline"] for line in lines)]
    stats = []
    for key, label in shared:
        having = [line["headline"] for line in lines if key in line["headline"]]
        hint = "" if len(having) == len(lines) else f"From {len(having)} of your {len(lines)} services"
        if key != "cost":
            stats.append({"label": label, "value": whole(sum(headline[key] for headline in having)), "unit": "", "hint": hint})
            continue
        # Money in two currencies is never added together: one card per currency.
        sums = {}
        for headline in having:
            currency = headline.get("currency") or ""
            sums[currency] = sums.get(currency, 0) + headline["cost"]
        if len(sums) > 1 and not sums.get("", 1):
            del sums[""]  # a service with nothing spent has no currency of its own
        for currency in sorted(sums):
            stats.append({"label": label, "value": money(sums[currency]), "unit": currency, "hint": hint})

    for line in lines:
        headline = line["headline"]
        line["cells"] = [
            {
                "text": NOTHING if key not in headline else money(headline[key]) if key == "cost" else whole(headline[key]),
                "unit": (headline.get("currency") or "") if key == "cost" and key in headline else "",
            }
            for key, _ in shared
        ]

    return page(request, "portal/dashboard.html", {
        "lines": lines, "stats": stats, "headings": [label for _, label in shared],
        "ranges": range_buttons(active, {}), "custom": active == "custom", "day_from": day_from, "day_to": day_to,
        "range_text": range_text(day_from, day_to),
    }, reports=reports)


# --- A report ---------------------------------------------------------------------

def sorted_table(report, request):
    """The report's table for the chosen days, in the order asked for with ?sort=clicks (or
    ?sort=-clicks, biggest first). Only a column that is in the table can be sorted by, so a
    column the owner did not share cannot even decide the order of the rows."""
    day_from, day_to, query, active = chosen_range(request, report.default_days)
    table = build_table(report, day_from, day_to)

    choice = request.GET.get("sort", "")
    descending = choice.startswith("-")
    key = choice[1:] if descending else choice
    if key not in [column.key for column in table.columns]:
        return table, "", day_from, day_to, query, active

    def order(row):
        value = row[key]
        return value.casefold() if isinstance(value, str) else value

    known = sorted((row for row in table.rows if row[key] is not None), key=order, reverse=descending)
    table.rows = known + [row for row in table.rows if row[key] is None]  # nothing to show goes last
    return table, choice, day_from, day_to, query, active


@auth.client_required
@require_safe
def report(request, slug):
    this = auth.get_report_or_404(request.client_user, slug)
    reports = list(auth.reports_for(request.client_user))
    table, sort, day_from, day_to, query, active = sorted_table(this, request)
    keep = {"sort": sort} if sort else {}

    headings = []
    for column in table.columns:
        number = column.kind != DIMENSION
        if sort.lstrip("-") == column.key:
            # Sorted by this column now: a click turns the order round.
            state = "descending" if sort.startswith("-") else "ascending"
            target = column.key if state == "descending" else f"-{column.key}"
        else:
            # A number column starts with the biggest, a name or date column with the first.
            state, target = "", f"-{column.key}" if number else column.key
        headings.append({
            "label": column.label, "number": number, "state": state,
            "address": "?" + urlencode({**query, "sort": target}),
        })

    rows = [[cell(column, row[column.key], table.currency) for column in table.columns] for row in table.rows]
    totals = []
    if rows and any(column.kind == DIMENSION for column in table.columns):
        for place, column in enumerate(table.columns):
            if column.kind == DIMENSION:
                totals.append({"text": "Total" if place == 0 else "", "number": False, "unit": ""})
            else:
                totals.append(cell(column, table.totals.get(column.key), table.currency))

    download = reverse("report_csv", args=[this.slug])
    if query or keep:
        download += "?" + urlencode({**query, **keep})
    return page(request, "portal/report.html", {
        "report": this, "headings": headings, "rows": rows, "totals": totals,
        "others": [other for other in reports if other.service_id == this.service_id and other.pk != this.pk],
        "ranges": range_buttons(active, keep), "custom": active == "custom", "day_from": day_from, "day_to": day_to,
        "range_text": range_text(day_from, day_to), "sort": sort,
        "updated": moment_text(table.updated_at), "download": download,
    }, reports=reports)


def csv_text(text):
    """Text from a campaign, made safe for a spreadsheet: a cell that starts with = + - or @
    would be run as a formula, so it gets a single quote in front and is shown as text."""
    text = str(text)
    if text[:1] in ("\t", "\r", "\n") or text.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def csv_cell(column, value):
    if value is None:
        return ""
    if column.kind == DIMENSION:
        return value.isoformat() if column.key == "day" else csv_text(value)
    if column.key in MONEY:
        return f"{value:.2f}"
    if column.key == "ctr":
        return f"{value * 100:.2f}%"
    if column.key == "conversions":
        return f"{Decimal(value):.2f}".rstrip("0").rstrip(".")
    return str(value)


@auth.client_required
@require_safe
def report_csv(request, slug):
    """The report as a file: the same shared columns, days and order as the page, nothing more.
    UTF-8 with a byte-order mark, so Excel shows Bangla names correctly."""
    this = auth.get_report_or_404(request.client_user, slug)
    table, sort, day_from, day_to, query, active = sorted_table(this, request)

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{this.slug}-{day_from.isoformat()}-to-{day_to.isoformat()}.csv"'
    response["X-Content-Type-Options"] = "nosniff"
    response.write("﻿")
    writer = csv.writer(response)
    if table.columns:
        writer.writerow([
            f"{column.label} ({table.currency})" if column.key in MONEY and table.currency else column.label
            for column in table.columns
        ])
    for row in table.rows:
        writer.writerow([csv_cell(column, row[column.key]) for column in table.columns])
    return response


# --- Profile ----------------------------------------------------------------------

def new_password_errors(user, current, new, again):
    """Why this new password is refused, as sentences; empty when it is fine."""
    if not new:
        return ["Type a new password."]
    if new != again:
        return ["The two new passwords are not the same."]
    if new == current:
        return ["The new password must be different from the current one."]
    try:
        password_validation.validate_password(new, user=user, password_validators=PASSWORD_RULES)
    except ValidationError as refused:
        return list(refused.messages)
    return []


@auth.client_required(before_password_change=True)
def profile(request):
    """The client's own name and password. Changing the password always needs the current one.
    While the password is still the one the owner set, this is the only page that opens."""
    user = request.client_user
    forced = user.must_change_password
    name, name_error, password_errors = user.name, "", []

    if request.method == "POST" and request.POST.get("form") == "name":
        name = " ".join(request.POST.get("name", "").split())
        if len(name) > NAME_LENGTH:
            name_error = f"A name can be {NAME_LENGTH} characters at most."
        else:
            user.name = name
            user.save(update_fields=["name"])
            messages.success(request, "Your name is saved.")
            return redirect("profile")

    if request.method == "POST" and request.POST.get("form") == "password":
        current, new, again = (request.POST.get(field, "") for field in ("current_password", "new_password", "new_password_again"))
        # Guessing the current password from a session left open is counted like guessing at the login.
        if auth.is_locked(request, user.email, "password"):
            password_errors = [TOO_MANY]
        elif not user.check_password(current):
            auth.note_failure(request, user.email, "password")
            password_errors = ["The current password is not right."]
        else:
            auth.clear_failures(request, user.email, "password")
            password_errors = new_password_errors(user, current, new, again)
            if not password_errors:
                user.set_password(new)
                user.must_change_password = False
                user.save(update_fields=["password", "must_change_password"])
                auth.keep_signed_in(request, user)
                messages.success(request, "Your password is changed.")
                return redirect("home" if forced else "profile")

    return page(request, "portal/profile.html", {
        "forced": forced, "name": name, "name_error": name_error, "password_errors": password_errors,
        "password_help": "At least 10 characters. Not only numbers, and not a common password.",
    })


# --- Live clicks ------------------------------------------------------------------

LIVE_DAYS = 7


def clock_text(moment):
    """When a link was last clicked: the time today, the date and time before that."""
    if not moment:
        return ""
    local = timezone.localtime(moment)
    return dateformat.format(local, "H:i:s") if local.date() == timezone.localdate() else dateformat.format(local, "j M, H:i")


def live_context(user, day_from, day_to):
    """The rows of the live table for this client: one per live link, with the numbers Links
    gives at this moment. Only the client's own links are ever asked for."""
    links = list(auth.live_links_for(user))
    try:
        answer = live.fetch([link.slug for link in links], day_from, day_to)
    except live.Unavailable:
        return {"rows": [], "totals": {}, "problem": True, "updated": ""}
    rows, totals = [], {"last_5_minutes": 0, "last_hour": 0, "today": 0, "clicks": 0}
    for link in links:
        numbers = answer["links"].get(link.slug)
        row = {"label": link.label or (numbers or {}).get("title") or link.slug, "address": link.address, "service": link.service.title, "known": bool(numbers)}
        if numbers:
            row.update({key: whole(numbers[key]) for key in ("last_5_minutes", "last_hour", "today", "clicks", "unique")})
            row["last_click"] = clock_text(numbers["last_click_at"])
            row["paused"] = not numbers["is_active"]
            for key in totals:
                totals[key] += numbers[key]
        rows.append(row)
    totals = {key: whole(value) for key, value in totals.items()}
    return {"rows": rows, "totals": totals, "problem": False, "updated": clock_text(answer["now"] or timezone.now())}


@auth.client_required
@require_safe
def live_clicks(request):
    """The live page. It is only there for a client who has live links."""
    user = request.client_user
    if not auth.live_links_for(user).exists():
        raise Http404
    day_from, day_to, query, active = chosen_range(request, LIVE_DAYS)
    return page(request, "portal/live.html", {
        **live_context(user, day_from, day_to),
        "refresh": reverse("live_table") + (f"?{urlencode(query)}" if query else ""),
        "ranges": range_buttons(active, {}), "custom": active == "custom", "day_from": day_from, "day_to": day_to,
        "range_text": range_text(day_from, day_to),
    })


@require_safe
def live_table(request):
    """Only the table, for the page's own refresh every few seconds. A client whose session
    ended is sent to the login page as a whole page, not into the table's place."""
    user = auth.current_user(request)
    if user is None or user.must_change_password:
        return HttpResponse(status=204, headers={"HX-Redirect": reverse("login")})
    if not auth.live_links_for(user).exists():
        raise Http404
    day_from, day_to, query, _ = chosen_range(request, LIVE_DAYS)
    context = live_context(user, day_from, day_to)
    context["refresh"] = reverse("live_table") + (f"?{urlencode(query)}" if query else "")
    response = render(request, "portal/_live_table.html", context)
    add_never_cache_headers(response)
    return response
