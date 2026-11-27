"""
Uploads: a CSV export from Google Ads or Meta Ads Manager, in three steps.

1. Upload: the file is kept (an Upload row, for history) and read, nothing else.
2. Preview: what the file holds and every row that can't be read. Nothing is imported yet.
3. Import: the rows are stored (core/importers/csv_import.py), replacing that source's rows
   for the days in the file.

Reading and storing belong to core; these pages only show what it says.
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.importers import csv_import
from core.models import DataSource, Upload

from ..forms import UploadForm, numeric
from .base import shown, staff_required

ROWS_SHOWN = 20
ERRORS_KEPT = 200
# The preview table: (heading, the key of a parsed row, is it a number).
PREVIEW = (
    ("Day", "day", False), ("Campaign", "campaign", False), ("Ad group / ad set", "ad_group", False), ("Ad", "ad", False),
    ("Placement", "placement", False), ("Impressions", "impressions", True), ("Clicks", "clicks", True),
    ("Cost", "cost", True), ("Conversions", "conversions", True),
)


def read(upload):
    """The stored file, read again. A file that is no longer on the disk reads as one error."""
    gone = csv_import.Parsed([], ["The file is no longer on the server. Upload it again."], None, None)
    if not upload.file:
        return gone
    try:
        # Opened from where it is stored, not from what the browser sent: the same bytes every time.
        with upload.file.storage.open(upload.file.name, "rb") as handle:
            return csv_import.parse(handle, upload.source.platform)
    except OSError:
        return gone


@staff_required
def upload_list(request):
    found = Upload.objects.select_related("source", "uploaded_by")
    context = {"uploads": found, "can_upload": DataSource.objects.filter(method=DataSource.UPLOAD).exists()}
    return render(request, "backoffice/uploads.html", context)


@staff_required
def upload_add(request):
    """Step 1: choose the data source and the file. The file is kept and read; nothing is imported."""
    if request.method == "POST":
        form = UploadForm(request.POST, request.FILES)
        if form.is_valid():
            upload = Upload.objects.create(source=form.cleaned_data["source"], file=form.cleaned_data["file"], uploaded_by=request.user)
            parsed = read(upload)
            upload.day_from, upload.day_to, upload.errors = parsed.day_from, parsed.day_to, parsed.errors[:ERRORS_KEPT]
            upload.save(update_fields=["day_from", "day_to", "errors"])
            return redirect("upload", upload_id=upload.pk)
    else:
        source_id = numeric(request.GET.get("source"))
        form = UploadForm(initial={"source": source_id} if source_id else {})
    return render(request, "backoffice/upload_form.html", {"form": form, "can_upload": form.fields["source"].queryset.exists()})


def preview_page(request, upload, parsed, refused=""):
    """Step 2: what the file holds. `refused` is why an import was turned down (it then offers
    "replace these days")."""
    rows = parsed.rows
    headings = [(label, key, number) for label, key, number in PREVIEW if any(row.get(key) for row in rows)]
    table = [[{"text": shown(key, row.get(key)), "number": number} for _, key, number in headings] for row in rows[:ROWS_SHOWN]]
    currencies = sorted({row["currency"] for row in rows if row["currency"]})
    context = {
        "upload": upload,
        "errors": parsed.errors,
        "row_count": len(rows),
        "campaign_count": len({row["campaign_id"] or row["campaign"] for row in rows}),
        "day_from": parsed.day_from,
        "day_to": parsed.day_to,
        "totals": {key: shown(key, sum(row[key] for row in rows)) for key in ("impressions", "clicks", "cost")},
        "currency": currencies[0] if len(currencies) == 1 else "",
        "headings": headings,
        "table": table,
        "rows_shown": ROWS_SHOWN,
        "placements": bool(rows) and "placement" in rows[0],
        "refused": refused,
    }
    return render(request, "backoffice/upload.html", context)


@staff_required
def upload(request, upload_id):
    found = get_object_or_404(Upload.objects.select_related("source", "uploaded_by"), pk=upload_id)
    return preview_page(request, found, read(found))


@staff_required
@require_POST
def upload_import(request, upload_id):
    """Step 3: store the rows. An upload is imported once; importing the same days again from
    another upload replaces them, so nothing is ever counted twice."""
    found = get_object_or_404(Upload.objects.select_related("source", "uploaded_by"), pk=upload_id)
    if found.rows_imported:
        messages.warning(request, "This file was already imported. Nothing changed.")
        return redirect("uploads")
    parsed = read(found)
    if not parsed.rows:
        messages.error(request, "There is nothing in this file to import.")
        return redirect("upload", upload_id=found.pk)
    try:
        count = csv_import.save(found.source, parsed, replace=request.POST.get("replace") == "on")
    except csv_import.Refused as refused:
        return preview_page(request, found, parsed, refused=str(refused))
    found.rows_imported = count
    found.save(update_fields=["rows_imported"])
    left_out = len(parsed.errors)
    note = f" {left_out} row{'' if left_out == 1 else 's'} with problems {'was' if left_out == 1 else 'were'} left out." if left_out else ""
    messages.success(request, f"Imported {count} row{'' if count == 1 else 's'} into {found.source.label}.{note}")
    return redirect("uploads")
