"""
Reports: what a client opens. The owner picks the service, how detailed the rows are, and ticks
the columns the client sees. "View as client" builds the table with the same code the client
site uses (core/tables.py), so it shows exactly the shared columns and nothing else.
"""

from django.conf import settings
from django.contrib import messages
from django.http.request import split_domain_port
from django.shortcuts import get_object_or_404, redirect, render

from core.columns import METRIC
from core.models import Company, Report, Service
from core.tables import build_table, date_range

from ..forms import ReportForm, numeric
from .base import reload_part, shown, staff_required

RANGES = (("today", "Today"), ("7", "7 days"), ("30", "30 days"), ("90", "90 days"))


def client_link(request, report):
    """The report's own address on the client site, for copying. (portal/urls.py: /reports/<slug>/)"""
    if not settings.PORTAL_HOSTS:
        return ""
    # Both sites sit behind the same proxy: a port in this page's address (local Docker) is the client site's too.
    port = split_domain_port(request.get_host())[1]
    host = settings.PORTAL_HOSTS[0] + (f":{port}" if port else "")
    return f"{request.scheme}://{host}/reports/{report.slug}/"


@staff_required
def report_list(request):
    found = list(Report.objects.select_related("service__company").order_by("service__company__name", "title"))
    for report in found:
        report.link = client_link(request, report)
    return render(request, "backoffice/reports.html", {"reports": found, "has_services": Service.objects.exists()})


def first_service(request):
    """The service a new report starts with: the one named in the address (?service=3), or the
    only service of the company named there (?company=2)."""
    service_id = numeric(request.GET.get("service"))
    if service_id:
        return service_id
    company = Company.objects.filter(pk=numeric(request.GET.get("company"))).first()
    services = list(company.services.all()[:2]) if company else []
    return services[0].pk if len(services) == 1 else None


@staff_required
def report_edit(request, report_id=None):
    """Add a report (no id) or change one."""
    report = get_object_or_404(Report, pk=report_id) if report_id else None
    if request.method == "POST":
        form = ReportForm(request.POST, instance=report)
        if form.is_valid():
            saved = form.save()
            messages.success(request, f"{saved.title} was saved." if report else f"{saved.title} was added.")
            return redirect("reports")
    else:
        # The level dropdown fetches this page again with ?level=…&columns=… to show that level's tick boxes.
        initial = {}
        if request.GET.get("level"):
            initial = {"level": request.GET["level"], "columns": request.GET.getlist("columns")}
        service_id = None if report else first_service(request)
        if service_id:
            initial["service"] = service_id
        form = ReportForm(instance=report, initial=initial)

    reload_part(form.fields["level"], request.path, "#level-columns", include="[name='columns']")
    context = {"form": form, "report": report, "link": client_link(request, report) if report else ""}
    return render(request, "backoffice/report_form.html", context)


@staff_required
def report_view(request, report_id):
    """View as client: the report's table as its company sees it, shared or not."""
    report = get_object_or_404(Report.objects.select_related("service__company"), pk=report_id)
    day_from, day_to = date_range(request.GET, report.default_days)
    table = build_table(report, day_from, day_to)
    money = {"cost", "cpc"}
    columns = [
        {"label": column.label + (f" ({table.currency})" if column.key in money and table.currency else ""), "number": column.kind == METRIC}
        for column in table.columns
    ]
    rows = [
        [{"text": shown(column.key, row[column.key]), "number": column.kind == METRIC, "long": column.key == "content"} for column in table.columns]
        for row in table.rows
    ]
    totals = [
        {"text": shown(column.key, table.totals[column.key]) if column.key in table.totals else "", "number": column.kind == METRIC}
        for column in table.columns
    ]
    if totals and not table.columns[0].kind == METRIC:
        totals[0]["text"] = "Total"
    # The button that is lit: the one pressed, "Custom" for typed dates, otherwise the report's own default.
    chosen = request.GET.get("range", "")
    if chosen not in dict(RANGES):
        chosen = "custom" if request.GET.get("from") else str(report.default_days)
    context = {
        "report": report, "table": table, "columns": columns, "rows": rows, "totals": totals,
        "day_from": day_from, "day_to": day_to, "ranges": RANGES, "chosen": chosen, "link": client_link(request, report),
    }
    return render(request, "backoffice/report_view.html", context)
