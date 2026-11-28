"""
The data of Marketian Analytics, shared by the back office and the client site.

A Company (a client) has Services (Google Ads, Meta Ads, SEO...). Campaign numbers arrive from
DataSources (a CSV upload, the Google Ads script, the Meta API) as MetricRows and PlacementRows.
MatchRules decide which Service a Campaign belongs to (core/matching.py); a campaign no rule
matches has no service and is shown to nobody. A Report shows one service's numbers with the
columns the owner ticked, to the ClientUsers of that company.

Numbers are stored exactly as the platform gave them: no markup, no currency conversion.
"""

from django.conf import settings
from django.contrib.auth import hashers
from django.db import models


class Company(models.Model):
    """A client of the owner."""

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80, unique=True)
    contact_name = models.CharField(max_length=200, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "companies"

    def __str__(self):
        return self.name


class Service(models.Model):
    """Something the owner does for a company. Campaigns and reports hang under it."""

    GOOGLE_ADS, META_ADS, SEO, OTHER = "google_ads", "meta_ads", "seo", "other"
    KINDS = [(GOOGLE_ADS, "Google Ads"), (META_ADS, "Meta Ads"), (SEO, "SEO"), (OTHER, "Other")]

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="services")
    kind = models.CharField(max_length=20, choices=KINDS)
    title = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["company__name", "title"]

    def __str__(self):
        return f"{self.company}: {self.title}"


class DataSource(models.Model):
    """One way numbers arrive for one ad account. The same ad account (platform + account_id) can
    have more than one source, e.g. an old CSV upload and the script that took over."""

    GOOGLE, META = "google", "meta"
    PLATFORMS = [(GOOGLE, "Google Ads"), (META, "Meta Ads")]
    SCRIPT, API, UPLOAD, PLUGIN = "script", "api", "upload", "plugin"
    METHODS = [(SCRIPT, "Google Ads script"), (API, "Meta Marketing API"), (UPLOAD, "CSV upload"), (PLUGIN, "Browser plugin")]
    # Sources that fetch by themselves. They own their days: a CSV may not quietly overwrite them.
    AUTOMATIC = (SCRIPT, API, PLUGIN)

    platform = models.CharField(max_length=10, choices=PLATFORMS)
    label = models.CharField(max_length=200)
    account_id = models.CharField(max_length=100, blank=True)
    method = models.CharField(max_length=10, choices=METHODS, default=UPLOAD)
    # The ad account's own currency (BDT, USD...), used when a row doesn't say.
    currency = models.CharField(max_length=3, blank=True)
    # The Google Ads script's token: only its hash is kept, like a password.
    token_hash = models.CharField(max_length=64, blank=True)
    # The Meta token, encrypted (it has to be sent to Meta again, so a hash won't do).
    secret_encrypted = models.TextField(blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    # The oldest day the Google Ads script has sent as history, days without numbers included.
    # The script goes on from here, so the whole history arrives over several runs.
    history_through = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["platform", "label"]

    def __str__(self):
        return self.label

    @property
    def is_automatic(self):
        return self.method in self.AUTOMATIC


class Campaign(models.Model):
    """A campaign as one source knows it. It belongs to one service as a whole, or to none."""

    ACCOUNT, NAME, MANUAL = "account", "name", "manual"
    ASSIGNED_BY = [(ACCOUNT, "Ad account"), (NAME, "Naming rule"), (MANUAL, "By hand")]

    source = models.ForeignKey(DataSource, on_delete=models.CASCADE, related_name="campaigns")
    external_id = models.CharField(max_length=200)
    name = models.CharField(max_length=500)
    # Set by core/matching.py only. Empty = unassigned: no client sees this campaign.
    service = models.ForeignKey(Service, null=True, blank=True, on_delete=models.SET_NULL, related_name="campaigns")
    assigned_by = models.CharField(max_length=10, blank=True, choices=ASSIGNED_BY)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["source", "external_id"], name="one_campaign_per_source_and_id")]

    def __str__(self):
        return self.name


class MetricRow(models.Model):
    """One day of one ad (or of one ad group or campaign, when the source isn't that detailed:
    the ids it doesn't have stay empty)."""

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="rows")
    day = models.DateField()
    ad_group_id = models.CharField(max_length=200, blank=True)  # Meta calls it an ad set
    ad_group_name = models.CharField(max_length=500, blank=True)
    ad_id = models.CharField(max_length=200, blank=True)
    ad_name = models.CharField(max_length=500, blank=True)
    final_url = models.CharField(max_length=2000, blank=True)
    # What the ad shows: its headlines, descriptions and the like, one kind per line.
    content = models.TextField(blank=True)
    impressions = models.PositiveBigIntegerField(default=0)
    clicks = models.PositiveBigIntegerField(default=0)
    cost = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    conversions = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    currency = models.CharField(max_length=3, blank=True)
    # Columns the source sent that we have no field for, kept as they came.
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["campaign", "day", "ad_group_id", "ad_id"], name="one_row_per_day_and_ad"),
        ]


class PlacementRow(models.Model):
    """One day of one placement (where the ad was shown). A breakdown of its own: these numbers
    are the same impressions cut another way, so they are never added to MetricRow totals."""

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="placement_rows")
    day = models.DateField()
    placement = models.CharField(max_length=200)
    impressions = models.PositiveBigIntegerField(default=0)
    clicks = models.PositiveBigIntegerField(default=0)
    cost = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    currency = models.CharField(max_length=3, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["campaign", "day", "placement"], name="one_row_per_day_and_placement"),
        ]


class MatchRule(models.Model):
    """How campaigns are given to a service. The owner picks the method from a dropdown;
    each method uses its own fields below. core/matching.py reads these."""

    ACCOUNT, NAME, MANUAL = Campaign.ACCOUNT, Campaign.NAME, Campaign.MANUAL
    METHODS = [(ACCOUNT, "By ad account"), (NAME, "By naming rule"), (MANUAL, "By hand")]
    ANY = "any"
    PLATFORMS = [(ANY, "Any platform")] + DataSource.PLATFORMS
    CAMPAIGN, AD_GROUP, AD, URL = "campaign", "ad_group", "ad", "url"
    FIELDS = [(CAMPAIGN, "Campaign name"), (AD_GROUP, "Ad group / ad set name"), (AD, "Ad name"), (URL, "Link")]
    CONTAINS, STARTS_WITH = "contains", "starts_with"
    COMPARISONS = [(CONTAINS, "contains"), (STARTS_WITH, "starts with")]

    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="rules")
    method = models.CharField(max_length=10, choices=METHODS)
    # By naming rule: only campaigns of this platform.
    platform = models.CharField(max_length=10, choices=PLATFORMS, default=ANY)
    # By ad account: everything in this source's ad account.
    source = models.ForeignKey(DataSource, null=True, blank=True, on_delete=models.CASCADE, related_name="rules")
    # By naming rule: where to look, how to compare, and the text.
    field = models.CharField(max_length=10, choices=FIELDS, default=CAMPAIGN)
    comparison = models.CharField(max_length=12, choices=COMPARISONS, default=CONTAINS)
    text = models.CharField(max_length=200, blank=True)
    # By hand: the ticked campaigns.
    campaigns = models.ManyToManyField(Campaign, blank=True, related_name="manual_rules")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        if self.method == self.NAME:
            return f"{self.get_field_display()} {self.get_comparison_display()} “{self.text}”"
        if self.method == self.ACCOUNT:
            return f"Everything in {self.source}"
        return "Picked by hand"


class Upload(models.Model):
    """A CSV file the owner uploaded, kept for history."""

    source = models.ForeignKey(DataSource, on_delete=models.CASCADE, related_name="uploads")
    file = models.FileField(upload_to="uploads/%Y/%m/")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    day_from = models.DateField(null=True, blank=True)
    day_to = models.DateField(null=True, blank=True)
    rows_imported = models.PositiveIntegerField(default=0)
    errors = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class Report(models.Model):
    """What a client opens: one service's numbers at one level of detail, with only the columns
    the owner ticked (keys of core/columns.py). Nothing outside `columns` ever leaves the server."""

    TABLE = "table"
    KINDS = [(TABLE, "Table")]
    CAMPAIGN, AD_GROUP, AD, PLACEMENT = "campaign", "ad_group", "ad", "placement"
    LEVELS = [(CAMPAIGN, "Campaigns"), (AD_GROUP, "Ad groups / ad sets"), (AD, "Ads"), (PLACEMENT, "Placements")]

    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="reports")
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80, unique=True)  # in the report's own link
    kind = models.CharField(max_length=10, choices=KINDS, default=TABLE)
    level = models.CharField(max_length=10, choices=LEVELS, default=CAMPAIGN)
    columns = models.JSONField(default=list, blank=True)
    default_days = models.PositiveSmallIntegerField(default=30)
    # Off = a draft: only the owner sees it.
    is_shared = models.BooleanField(default=False)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return self.title


class ClientUser(models.Model):
    """A login for the client site, made by the owner. Not a Django user on purpose: a client can
    never be staff, and a staff account can never be mistaken for a client."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="users")
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=200, blank=True)
    password = models.CharField(max_length=128, blank=True)  # a hash, never the password itself
    is_active = models.BooleanField(default=True)
    # The owner set the password: the client picks their own at the next sign-in.
    must_change_password = models.BooleanField(default=True)
    last_login = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["email"]

    def __str__(self):
        return self.email

    def save(self, *args, **kwargs):
        # One spelling per address, so "Client@x.com" can't be a second account or fail to sign in.
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def set_password(self, raw_password):
        self.password = hashers.make_password(raw_password)

    def check_password(self, raw_password):
        # No password set yet (or an empty one typed) is never a match.
        if not raw_password or not self.password:
            return False
        return hashers.check_password(raw_password, self.password)


class ReportAccess(models.Model):
    """Narrows what one client user may open. A user with no rows here sees every shared report
    of their company; a user with rows sees only those reports."""

    user = models.ForeignKey(ClientUser, on_delete=models.CASCADE, related_name="report_access")
    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="access")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "report"], name="one_access_row_per_user_and_report")]


class LiveLink(models.Model):
    """A short link of links.marketian.net that one of a service's ads sends people to. Its
    clicks are not stored here: they are asked from Links when a page is shown (core/live.py)."""

    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="live_links")
    slug = models.SlugField(max_length=60)  # the part after the slash, as in Links
    label = models.CharField(max_length=200, blank=True)
    is_shared = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["service__company__name", "service__title", "label", "slug"]
        constraints = [models.UniqueConstraint(fields=["service", "slug"], name="one_live_link_per_service_and_slug")]

    def __str__(self):
        return f"{self.label or self.slug} ({self.service})"

    @property
    def address(self):
        from . import live

        return live.public_address(self.slug)
