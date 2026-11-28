"""
Campaigns and who they belong to.

The campaign list shows every campaign that has arrived, with filters, and lets the owner tick
some and give them to a service ("Assign to…", which makes a by-hand assignment). The
Assignments pages hold the three ways of assigning: by ad account, by naming rule, by hand.

Nothing here decides which campaign goes where: core/matching.py does. These pages save an
assignment (a MatchRule), show what it would change first (matching.preview), and run
matching.apply_rules after every change.
"""

from urllib.parse import parse_qsl, urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core import matching
from core.models import Campaign, DataSource, MatchRule

from ..forms import AssignForm, MatchRuleForm, numeric, services_to_pick
from .base import reload_part, staff_required

PER_PAGE = 100
ASSIGNED, UNASSIGNED = "assigned", "unassigned"
FILTERS = ("q", "source", "service", "status")


def kept_filters(text):
    """The campaign list's filters, as the query string to go back to it with. Only the
    filters we know are kept, so nothing else typed into the address travels along."""
    return urlencode([(key, value) for key, value in parse_qsl(text or "") if key in FILTERS and value])


def campaigns_address(filters=""):
    return reverse("campaigns") + (f"?{filters}" if filters else "")


@staff_required
def campaign_list(request):
    # Lower: "ssg reels" belongs next to "SSG Fan Sale", whatever the database's own order is.
    found = Campaign.objects.select_related("source", "service__company").order_by(Lower("name"), "pk")
    chosen = {
        "q": request.GET.get("q", "").strip(),
        "source": numeric(request.GET.get("source")),
        "service": numeric(request.GET.get("service")),
        "status": request.GET.get("status") if request.GET.get("status") in (ASSIGNED, UNASSIGNED) else "",
    }
    if chosen["q"]:
        found = found.filter(name__icontains=chosen["q"])
    if chosen["source"]:
        found = found.filter(source_id=chosen["source"])
    if chosen["service"]:
        found = found.filter(service_id=chosen["service"])
    if chosen["status"] == ASSIGNED:
        found = found.filter(service__isnull=False)
    elif chosen["status"] == UNASSIGNED:
        found = found.filter(service__isnull=True)

    filters = kept_filters(request.GET.urlencode())
    context = {
        "page": Paginator(found, PER_PAGE).get_page(request.GET.get("page")),
        "chosen": chosen,
        "filters": filters,
        "filtered": any(chosen.values()),
        "anything": Campaign.objects.exists(),
        "unassigned_count": Campaign.objects.filter(service__isnull=True).count(),
        "sources": DataSource.objects.all(),
        "services": services_to_pick(),
    }
    return render(request, "backoffice/campaigns.html", context)


@staff_required
@require_POST
def campaigns_assign(request):
    """The list's "Assign to…": first a page saying what will change, then (confirm) a by-hand
    assignment for the ticked campaigns."""
    filters = kept_filters(request.POST.get("filters"))
    form = AssignForm(request.POST)
    if not form.is_valid():
        for errors in form.errors.values():
            messages.error(request, " ".join(errors))
        return redirect(campaigns_address(filters))

    service, picked = form.cleaned_data["service"], list(form.cleaned_data["campaigns"])
    rule = MatchRule(service=service, method=MatchRule.MANUAL)
    if request.POST.get("confirm"):
        with transaction.atomic():
            rule.save()
            rule.campaigns.set(picked)
            matching.apply_rules(picked)
        count = len(picked)
        messages.success(request, f"{count} campaign{'' if count == 1 else 's'} assigned to {service}.")
        return redirect(campaigns_address(filters))

    # Only the ticked campaigns are assigned on confirm, so only they are shown.
    ticked = {campaign.pk for campaign in picked}
    moves = [move for move in matching.preview(rule, campaigns=picked) if move[0].pk in ticked]
    context = {"service": service, "picked": picked, "moves": moves, "staying": len(picked) - len(moves), "filters": filters}
    return render(request, "backoffice/campaigns_assign.html", context)


# --- Assignments ----------------------------------------------------------------------------------

@staff_required
def assignment_list(request):
    rules = MatchRule.objects.select_related("service__company", "source").annotate(picked_count=Count("campaigns"))
    return render(request, "backoffice/assignments.html", {"rules": rules})


@staff_required
def assignment_edit(request, rule_id=None):
    """Add an assignment (no id) or change one. Two steps, always: "See what will change" shows
    the campaigns that would move; "Save" is only offered under that list, and only saves the
    form whose list was shown (the fingerprint)."""
    rule = get_object_or_404(MatchRule, pk=rule_id) if rule_id else None
    moves, previewed = None, ""

    if request.method == "POST":
        form = MatchRuleForm(request.POST, instance=rule)
        if form.is_valid():
            if "save" in request.POST and request.POST.get("previewed") == form.fingerprint():
                with transaction.atomic():
                    saved = form.save()
                    changed = matching.apply_rules()
                messages.success(request, f"Saved: {saved}. {changed} campaign{'' if changed == 1 else 's'} changed.")
                return redirect("assignments")
            # form.instance is the assignment as it would be saved; nothing is stored yet.
            moves = matching.preview(form.instance, campaigns=form.picked())
            previewed = form.fingerprint()
    else:
        initial = {key: request.GET[key] for key in ("method",) if request.GET.get(key)}
        if not rule:
            initial.setdefault("method", MatchRule.ACCOUNT)
        if not rule and numeric(request.GET.get("service")):
            initial["service"] = numeric(request.GET.get("service"))
        form = MatchRuleForm(instance=rule, initial=initial)

    reload_part(form.fields["method"], request.path, "#method-fields")
    context = {"form": form, "rule": rule, "moves": moves, "previewed": previewed}
    return render(request, "backoffice/assignment_form.html", context)


@staff_required
def assignment_delete(request, rule_id):
    """Remove an assignment: a page that says which campaigns lose their place, then (POST) the removal."""
    rule = get_object_or_404(MatchRule.objects.select_related("service__company", "source"), pk=rule_id)
    if request.method == "POST":
        described = str(rule)
        with transaction.atomic():
            rule.delete()
            changed = matching.apply_rules()
        messages.success(request, f"Removed: {described}. {changed} campaign{'' if changed == 1 else 's'} changed.")
        return redirect("assignments")
    # Without this assignment = with it switched off.
    without = MatchRule.objects.get(pk=rule.pk)
    without.is_active = False
    return render(request, "backoffice/assignment_delete.html", {"rule": rule, "moves": matching.preview(without)})
