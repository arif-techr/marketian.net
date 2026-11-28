"""Live links: the short links (links.marketian.net) whose clicks a client watches as they happen."""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from core import live
from core.models import LiveLink

from ..forms import LiveLinkForm, numeric
from .base import staff_required


def with_numbers(links):
    """Each live link with its numbers of today, when Links can be asked. Returns (links, problem)."""
    today = timezone.localdate()
    try:
        answer = live.fetch([link.slug for link in links], today, today)
    except live.Unavailable as problem:
        return links, str(problem)
    for link in links:
        link.numbers = answer["links"].get(link.slug)
        link.is_missing = link.slug in answer["missing"]
    return links, ""


@staff_required
def live_link_list(request):
    links = list(LiveLink.objects.select_related("service__company"))
    links, problem = with_numbers(links)
    return render(request, "backoffice/live_links.html", {"links": links, "problem": problem, "configured": live.configured()})


@staff_required
def live_link_edit(request, link_id=None):
    """Add a live link (no id) or change one."""
    found = get_object_or_404(LiveLink, pk=link_id) if link_id else None
    initial = {}
    if not found and numeric(request.GET.get("service")):
        initial["service"] = numeric(request.GET.get("service"))
    form = LiveLinkForm(request.POST or None, instance=found, initial=initial)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"{saved} was saved." if found else f"{saved} was added.")
        return redirect("live_links")
    return render(request, "backoffice/live_link_form.html", {"form": form, "link": found, "configured": live.configured()})


@staff_required
def live_link_delete(request, link_id):
    """Remove a live link from a client's page: a page that asks first, then (POST) the removal.
    The short link itself, and its clicks, stay in Links."""
    found = get_object_or_404(LiveLink.objects.select_related("service__company"), pk=link_id)
    if request.method == "POST":
        described = str(found)
        found.delete()
        messages.success(request, f"Removed: {described}.")
        return redirect("live_links")
    return render(request, "backoffice/live_link_delete.html", {"link": found})
