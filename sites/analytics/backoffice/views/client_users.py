"""
Client users: the logins of analytics.marketian.net. Only made here; a client can't register.

A password is typed by the member of staff, stored as a hash at once, and never shown: not on a
page, not in a message. A reset is the same: type the new one, and the client must choose their
own at the next sign-in (must_change_password).
"""

from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.models import ClientUser, Company

from ..forms import ClientUserForm, NewClientUserForm, ResetPasswordForm, numeric
from .base import reload_part, staff_required


@staff_required
def client_user_list(request):
    found = ClientUser.objects.select_related("company").annotate(narrowed=Count("report_access")).order_by("company__name", "email")
    return render(request, "backoffice/client_users.html", {"users": found, "has_companies": Company.objects.exists()})


@staff_required
def client_user_edit(request, user_id=None):
    """Add a client user (no id: with a first password) or change one (no password here)."""
    person = get_object_or_404(ClientUser, pk=user_id) if user_id else None
    form_class = ClientUserForm if person else NewClientUserForm
    if request.method == "POST":
        form = form_class(request.POST, instance=person)
        if form.is_valid():
            saved = form.save()
            if person:
                messages.success(request, f"{saved.email} was saved.")
            else:
                messages.success(request, f"{saved.email} was added. Give them the password yourself: they choose their own at the first sign-in.")
            return redirect("client_users")
    else:
        # The company dropdown fetches this page again with ?company=… to list that company's reports.
        company_id = numeric(request.GET.get("company"))
        form = form_class(instance=person, initial={"company": company_id} if company_id else {})

    reload_part(form.fields["company"], request.path, "#company-reports")
    return render(request, "backoffice/client_user_form.html", {"form": form, "person": person})


@staff_required
def client_user_password(request, user_id):
    """Set a new password for a client who lost theirs."""
    person = get_object_or_404(ClientUser, pk=user_id)
    form = ResetPasswordForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save(person)
        messages.success(request, f"New password set for {person.email}. They will be asked to choose their own at the next sign-in.")
        return redirect("client_users")
    return render(request, "backoffice/client_user_password.html", {"form": form, "person": person})


@staff_required
def client_user_deactivate(request, user_id):
    """Switch a login off: a page that asks first, then (POST) does it. Nothing is deleted."""
    person = get_object_or_404(ClientUser, pk=user_id)
    if request.method == "POST":
        person.is_active = False
        person.save(update_fields=["is_active"])
        messages.success(request, f"{person.email} can no longer sign in.")
        return redirect("client_users")
    return render(request, "backoffice/client_user_deactivate.html", {"person": person})


@staff_required
@require_POST
def client_user_activate(request, user_id):
    person = get_object_or_404(ClientUser, pk=user_id)
    person.is_active = True
    person.save(update_fields=["is_active"])
    messages.success(request, f"{person.email} can sign in again.")
    return redirect("client_users")
