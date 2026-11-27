"""Companies (the owner's clients) and the services he provides to each."""

from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render

from core.models import ClientUser, Company, Report, Service

from ..forms import CompanyForm, ServiceForm, numeric
from .base import staff_required


@staff_required
def company_list(request):
    found = Company.objects.annotate(
        service_count=Count("services", distinct=True), user_count=Count("users", distinct=True),
    )
    return render(request, "backoffice/companies.html", {"companies": found})


@staff_required
def company(request, company_id):
    """One company with everything that hangs under it: its services, reports and client users."""
    found = get_object_or_404(Company, pk=company_id)
    context = {
        "company": found,
        "services": found.services.annotate(campaign_count=Count("campaigns", distinct=True), report_count=Count("reports", distinct=True)),
        "reports": Report.objects.filter(service__company=found).select_related("service"),
        "users": ClientUser.objects.filter(company=found),
    }
    return render(request, "backoffice/company.html", context)


@staff_required
def company_edit(request, company_id=None):
    """Add a company (no id) or change one."""
    found = get_object_or_404(Company, pk=company_id) if company_id else None
    form = CompanyForm(request.POST or None, instance=found)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"{saved.name} was saved." if found else f"{saved.name} was added.")
        return redirect("company", company_id=saved.pk)
    return render(request, "backoffice/company_form.html", {"form": form, "company": found})


@staff_required
def service_list(request):
    found = Service.objects.select_related("company").annotate(
        campaign_count=Count("campaigns", distinct=True), report_count=Count("reports", distinct=True),
    )
    return render(request, "backoffice/services.html", {"services": found})


@staff_required
def service_edit(request, service_id=None):
    """Add a service under a company (the company page's button names it: ?company=3) or change one."""
    found = get_object_or_404(Service, pk=service_id) if service_id else None
    initial = {} if found else {"company": numeric(request.GET.get("company"))}
    form = ServiceForm(request.POST or None, instance=found, initial=initial)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"{saved.title} was saved." if found else f"{saved.title} was added to {saved.company}.")
        return redirect("company", company_id=saved.company_id)
    return render(request, "backoffice/service_form.html", {"form": form, "service": found})
