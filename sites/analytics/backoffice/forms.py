"""
The forms of the back office. They only check and save what the owner typed; the rules about
campaigns (core/matching.py), columns (core/columns.py) and importing (core/importers) stay in core.
"""

import hashlib
import json

from django import forms
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from core import live
from core.columns import columns_for
from core.models import Campaign, ClientUser, Company, DataSource, LiveLink, MatchRule, Report, ReportAccess, Service

MAX_CSV_BYTES = 10 * 1024 * 1024


def unique_slug(model, text, fallback, own_pk=None, max_length=80):
    """A slug nobody else has: "acme", then "acme-2"... `fallback` is for a name with no Latin
    letters or digits (a Bangla name), which gives an empty slug."""
    base = slugify(text)[: max_length - 8].strip("-") or fallback
    slug, number = base, 1
    while model.objects.filter(slug=slug).exclude(pk=own_pk).exists():
        number += 1
        slug = f"{base}-{number}"
    return slug


def numeric(value):
    """An id that came in from the page, or None when it isn't a number."""
    return int(value) if str(value or "").isdigit() else None


# --- Companies, services, data sources ----------------------------------------------------------

class CompanyForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = ["name", "contact_name", "email", "phone", "address", "is_active"]
        labels = {"name": "Company name", "contact_name": "Contact person", "is_active": "Active"}
        help_texts = {"is_active": "Untick when you no longer work for this company."}
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}

    def save(self, commit=True):
        if not self.instance.slug:
            self.instance.slug = unique_slug(Company, self.instance.name, "company")
        return super().save(commit)


class ServiceForm(forms.ModelForm):
    class Meta:
        model = Service
        fields = ["company", "kind", "title", "is_active"]
        labels = {"kind": "What you do for them", "title": "Name", "is_active": "Active"}
        help_texts = {"title": "What the client sees, for example “Facebook ads”. Leave it empty to use the line above."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["company"].empty_label = "Choose a company"
        self.fields["kind"].choices = [("", "Choose one")] + Service.KINDS
        self.fields["title"].required = False

    def clean(self):
        data = super().clean()
        if not data.get("title") and data.get("kind"):
            data["title"] = dict(Service.KINDS)[data["kind"]]
        return data


class DataSourceForm(forms.ModelForm):
    """The secrets of a source (the script's token, the Meta token) are not in this form: they
    are never shown and never changed here."""

    # Not the model's own 3-character field: "taka" should get our message, not "at most 3 characters".
    currency = forms.CharField(
        required=False, max_length=20,
        help_text="The ad account's own currency as three letters, for example BDT or USD. Used when a file doesn't name one.",
    )

    class Meta:
        model = DataSource
        fields = ["platform", "label", "account_id", "method", "currency"]
        labels = {"label": "Name", "account_id": "Ad account ID", "method": "How the numbers arrive"}
        help_texts = {
            "label": "A name you will recognise, for example “SSG Google Ads”.",
            "account_id": "As the platform shows it: 123-456-7890 for Google Ads, act_1234567890 for Meta Ads.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["platform"].choices = [("", "Choose a platform")] + DataSource.PLATFORMS
        self.fields["account_id"].required = True

    def clean_account_id(self):
        return self.cleaned_data["account_id"].strip()

    def clean_currency(self):
        currency = self.cleaned_data["currency"].strip().upper()
        if currency and not (len(currency) == 3 and currency.isascii() and currency.isalpha()):
            raise forms.ValidationError("Type the three-letter code, for example BDT.")
        return currency

    def clean(self):
        data = super().clean()
        platform, method = data.get("platform"), data.get("method")
        if platform and method == DataSource.SCRIPT and platform != DataSource.GOOGLE:
            self.add_error("method", "The Google Ads script only works for Google Ads.")
        if platform and method == DataSource.API and platform != DataSource.META:
            self.add_error("method", "The Meta Marketing API only works for Meta Ads.")
        return data


class SourceChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, source):
        return f"{source.label} ({source.account_id})" if source.account_id else source.label


# --- Campaigns and assignments ------------------------------------------------------------------

class CampaignsField(forms.ModelMultipleChoiceField):
    """Tick boxes for campaigns, each saying where it comes from and where it is now."""

    def label_from_instance(self, campaign):
        now = str(campaign.service) if campaign.service_id else "Unassigned"
        return f"{campaign.name} · {campaign.source.label} · {now}"


def campaigns_to_pick():
    return Campaign.objects.select_related("source", "service__company").order_by("name", "pk")


def services_to_pick():
    return Service.objects.select_related("company")


class AssignForm(forms.Form):
    """The campaign list's "Assign to…": the ticked campaigns and the service they go to."""

    service = forms.ModelChoiceField(
        queryset=Service.objects.none(), empty_label="Choose a company and service",
        error_messages={"required": "Choose the company and service to assign the campaigns to."},
    )
    campaigns = forms.ModelMultipleChoiceField(queryset=Campaign.objects.none(), error_messages={"required": "Tick at least one campaign."})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = services_to_pick()
        self.fields["campaigns"].queryset = campaigns_to_pick()


class MatchRuleForm(forms.ModelForm):
    """One assignment. The method comes from a dropdown; only that method's fields are shown
    (templates/backoffice/assignment_form.html) and only they are kept: the others are put back
    to "nothing", so a rule switched from one method to another carries no leftovers."""

    method = forms.ChoiceField(label="How to assign", choices=MatchRule.METHODS)
    source = SourceChoiceField(label="Ad account", queryset=DataSource.objects.all(), required=False, empty_label="Choose an ad account")
    campaigns = CampaignsField(label="Campaigns", queryset=Campaign.objects.none(), required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = MatchRule
        fields = ["service", "method", "source", "platform", "field", "comparison", "text", "campaigns", "is_active"]
        labels = {
            "service": "Company and service", "platform": "Platform", "field": "Look at", "comparison": "Which",
            "text": "This text", "is_active": "Switched on",
        }
        help_texts = {
            "text": "Capital and small letters count as the same.",
            "is_active": "Untick to keep the assignment but stop it from working.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = services_to_pick()
        self.fields["service"].empty_label = "Choose a company and service"
        self.fields["campaigns"].queryset = campaigns_to_pick()
        for name in ("platform", "field", "comparison"):
            self.fields[name].required = False

    @property
    def shown_method(self):
        """The method whose fields the page shows."""
        method = self["method"].value()
        return method if method in dict(MatchRule.METHODS) else MatchRule.ACCOUNT

    def clean(self):
        data = super().clean()
        method = data.get("method")

        if method != MatchRule.ACCOUNT:
            data["source"] = None
        elif not data.get("source"):
            self.add_error("source", "Choose the ad account.")

        if method != MatchRule.NAME:
            data.update(platform=MatchRule.ANY, field=MatchRule.CAMPAIGN, comparison=MatchRule.CONTAINS, text="")
        else:
            data["platform"] = data.get("platform") or MatchRule.ANY
            data["field"] = data.get("field") or MatchRule.CAMPAIGN
            data["comparison"] = data.get("comparison") or MatchRule.CONTAINS
            data["text"] = (data.get("text") or "").strip()
            if not data["text"] and "text" not in self.errors:
                self.add_error("text", "Type the text to look for.")

        if method != MatchRule.MANUAL:
            data["campaigns"] = Campaign.objects.none()
        elif not data.get("campaigns") and "campaigns" not in self.errors:
            self.add_error("campaigns", "Tick at least one campaign.")
        return data

    def picked(self):
        """The ticked campaigns of a by-hand assignment; None for the other methods."""
        if self.cleaned_data["method"] != MatchRule.MANUAL:
            return None
        return list(self.cleaned_data["campaigns"])

    def fingerprint(self):
        """Stands for exactly what was filled in. The page carries the fingerprint of the form
        whose preview was shown; saving is only done when it still matches, so nothing is ever
        saved that the owner hasn't seen the effect of."""
        data = self.cleaned_data
        parts = [
            self.instance.pk, data["service"].pk, data["method"], data["source"].pk if data["source"] else None,
            data["platform"], data["field"], data["comparison"], data["text"],
            sorted(campaign.pk for campaign in data["campaigns"]), data["is_active"],
        ]
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:32]


# --- Reports ------------------------------------------------------------------------------------

DAYS = [(7, "The last 7 days"), (30, "The last 30 days"), (90, "The last 90 days")]


class ReportForm(forms.ModelForm):
    """A report: which service, how detailed, and the columns the client sees. The tick boxes
    are the columns of the chosen level only (core/columns.py)."""

    columns = forms.MultipleChoiceField(label="Columns the client sees", widget=forms.CheckboxSelectMultiple, required=False)
    default_days = forms.TypedChoiceField(label="Shown when the report is opened", coerce=int, choices=DAYS, initial=30)

    class Meta:
        model = Report
        fields = ["service", "title", "slug", "level", "columns", "default_days", "is_shared"]
        labels = {"service": "Company and service", "slug": "Link name", "level": "One row for each", "is_shared": "Shared with the client"}
        help_texts = {
            "title": "The client sees this name.",
            "slug": "The last part of the report's link: small letters, numbers and dashes. Leave it empty to make one from the title.",
            "is_shared": "Untick to keep it as a draft that only you can see.",
        }
        error_messages = {"slug": {"unique": "Another report already has this link name."}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = services_to_pick()
        self.fields["service"].empty_label = "Choose a company and service"
        self.fields["slug"].required = False

        level = self["level"].value()
        self.level = level if level in dict(Report.LEVELS) else Report.CAMPAIGN
        self.level_columns = columns_for(self.level)
        self.fields["columns"].choices = [(column.key, column.label) for column in self.level_columns]

        days = self.instance.default_days
        if days not in dict(DAYS):  # set somewhere else: keep it choosable
            self.fields["default_days"].choices = sorted(DAYS + [(days, f"The last {days} days")])

    def clean(self):
        data = super().clean()
        ticked = set(data.get("columns") or ())
        data["columns"] = [column.key for column in self.level_columns if column.key in ticked]
        if not data["columns"] and "columns" not in self.errors:
            self.add_error("columns", "Tick at least one column.")
        if not data.get("slug") and "slug" not in self.errors and data.get("service") and data.get("title"):
            data["slug"] = unique_slug(Report, f"{data['service'].company.name} {data['title']}", "report", self.instance.pk)
        return data


# --- Client users -------------------------------------------------------------------------------

class ReportsField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, report):
        return f"{report.title} ({report.service.title})" + ("" if report.is_shared else " · not shared yet")


class NewPassword(forms.Form):
    """A password the staff member types for a client, twice so a slip of the finger shows.
    It is never shown again: not on this page after an error, not anywhere after saving."""

    password1 = forms.CharField(
        label="Password", min_length=8, max_length=128, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="At least 8 characters. Give it to the client yourself: they choose their own at the first sign-in.",
    )
    password2 = forms.CharField(
        label="Type it again", max_length=128, strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean(self):
        data = super().clean()
        if data.get("password1") and data.get("password2") is not None and data["password1"] != data["password2"]:
            self.add_error("password2", "The two passwords are not the same.")
        return data


class ClientUserForm(forms.ModelForm):
    """A client's login: who, which company, and which reports. No rows in ReportAccess means
    "every shared report of their company"; rows narrow it to those reports."""

    ALL, CHOSEN = "all", "chosen"
    access = forms.ChoiceField(
        label="Reports they can open", widget=forms.RadioSelect, initial=ALL,
        choices=[(ALL, "Every shared report of their company"), (CHOSEN, "Only the reports I tick")],
    )
    reports = ReportsField(label="Reports", queryset=Report.objects.none(), required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = ClientUser
        fields = ["name", "email", "company"]
        help_texts = {"email": "They sign in with this."}
        error_messages = {"email": {"unique": "Another client user already has this email."}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].required = True
        self.fields["company"].empty_label = "Choose a company"
        if self.instance.pk and not self.is_bound:
            ticked = list(self.instance.report_access.values_list("report_id", flat=True))
            self.initial.setdefault("access", self.CHOSEN if ticked else self.ALL)
            self.initial.setdefault("reports", ticked)
        # Only the reports of the company picked on the page can be ticked.
        self.company_id = numeric(self["company"].value())
        self.fields["reports"].queryset = (
            Report.objects.filter(service__company_id=self.company_id).select_related("service").order_by("service__title", "title")
        )

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean(self):
        data = super().clean()
        if data.get("access") != self.CHOSEN:
            data["reports"] = Report.objects.none()
        elif not data.get("reports") and "reports" not in self.errors:
            self.add_error("reports", "Tick at least one report, or choose every shared report.")
        return data

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get("password1")
        if password:
            user.set_password(password)
            user.must_change_password = True
        user.save()
        ReportAccess.objects.filter(user=user).delete()
        ReportAccess.objects.bulk_create(ReportAccess(user=user, report=report) for report in self.cleaned_data["reports"])
        return user


class NewClientUserForm(NewPassword, ClientUserForm):
    pass


class ResetPasswordForm(NewPassword):
    def save(self, user):
        user.set_password(self.cleaned_data["password1"])
        user.must_change_password = True
        user.save(update_fields=["password", "must_change_password"])
        return user


# --- Uploads ------------------------------------------------------------------------------------

class UploadForm(forms.Form):
    source = SourceChoiceField(
        label="Data source", queryset=DataSource.objects.filter(method=DataSource.UPLOAD), empty_label="Choose a data source",
        help_text="The ad account this file is from. Only sources that take CSV files are listed.",
    )
    file = forms.FileField(label="CSV file", help_text="The export from Google Ads or Meta Ads Manager, with one row per day.")

    def clean_file(self):
        file = self.cleaned_data["file"]
        if not file.name.lower().endswith(".csv"):
            raise forms.ValidationError("That isn't a CSV file. Export the report as CSV and upload that.")
        if file.size > MAX_CSV_BYTES:
            raise forms.ValidationError("That file is larger than 10 MB. Export fewer days at a time.")
        return file


# --- Live links -----------------------------------------------------------------------------------

class LiveLinkForm(forms.ModelForm):
    """A short link of Links under a client's service. The short name may be pasted as the whole
    address. When Links can be asked, a name it doesn't answer for is refused here."""

    slug = forms.CharField(
        label="Short link", max_length=300,
        help_text="The short link, or only its name: links.marketian.net/eid-sale or eid-sale. It must be one of your own links.",
    )

    class Meta:
        model = LiveLink
        fields = ["service", "slug", "label", "is_shared"]
        labels = {"service": "Company and service", "label": "Name the client sees", "is_shared": "Show it to the client"}
        help_texts = {"label": "For example “Eid sale: Facebook ad”. Empty: the link's own title."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = services_to_pick()
        self.fields["service"].empty_label = "Choose a company and service"

    def clean_slug(self):
        slug = live.clean_slug(self.cleaned_data["slug"])
        if not slug or len(slug) > 60 or not all(letter.isalnum() or letter in "-_" for letter in slug):
            raise forms.ValidationError("That is not a short link name. Use the part after the slash, for example eid-sale.")
        if not live.configured():
            return slug  # can't be checked yet; the list page says so
        today = timezone.localdate()
        try:
            answer = live.fetch([slug], today, today)
        except live.Unavailable as problem:
            raise forms.ValidationError(f"This could not be checked: {problem}") from problem
        if slug in answer["missing"]:
            raise forms.ValidationError("Links has no short link with this name among your own links.")
        return slug

    def clean(self):
        data = super().clean()
        service, slug = data.get("service"), data.get("slug")
        if service and slug and LiveLink.objects.filter(service=service, slug=slug).exclude(pk=self.instance.pk).exists():
            self.add_error("slug", "This service already has that short link.")
        return data
