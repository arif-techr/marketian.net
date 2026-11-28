"""Data sources: where the campaign numbers of one ad account come from."""

from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from core.models import DataSource

from ..forms import DataSourceForm
from .base import staff_required

# A source whose numbers are older than this is flagged: clients are looking at old numbers.
STALE_AFTER = timedelta(days=2)

OK, STALE, ERROR, EMPTY = "ok", "stale", "error", "empty"


def sources_with_state():
    """Every data source with, worked out here:
    - updated_at: when its numbers last arrived (its last sync, or its last imported CSV file),
    - days_old: how many whole days ago that was, and is_old: two days or more,
    - state: "error" (its last sync failed), "empty" (nothing has ever arrived),
      "stale" (nothing for two days or more) or "ok".
    """
    now = timezone.now()
    found = list(DataSource.objects.annotate(
        last_upload=Max("uploads__created_at", filter=Q(uploads__rows_imported__gt=0)),
        campaign_count=Count("campaigns", distinct=True),
    ))
    for source in found:
        times = [time for time in (source.last_sync_at, source.last_upload) if time]
        source.updated_at = max(times) if times else None
        source.days_old = (now - source.updated_at).days if source.updated_at else None
        source.is_old = source.updated_at is not None and now - source.updated_at >= STALE_AFTER
        if source.last_error:
            source.state = ERROR
        elif source.updated_at is None:
            source.state = EMPTY
        elif source.is_old:
            source.state = STALE
        else:
            source.state = OK
    return found


@staff_required
def source_list(request):
    return render(request, "backoffice/sources.html", {"sources": sources_with_state()})


@staff_required
def source_edit(request, source_id=None):
    """Add a data source (no id) or change one. Its secrets are not part of this page."""
    found = get_object_or_404(DataSource, pk=source_id) if source_id else None
    form = DataSourceForm(request.POST or None, instance=found)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"{saved.label} was saved." if found else f"{saved.label} was added.")
        script = saved.platform == DataSource.GOOGLE and saved.method == DataSource.SCRIPT
        if (script or saved.method == DataSource.PLUGIN) and not saved.token_hash:
            return redirect("source_feed", source_id=saved.pk)  # next step: the key and the script
        return redirect("sources")
    return render(request, "backoffice/source_form.html", {"form": form, "source": found})
