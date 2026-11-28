"""
Which service a campaign belongs to.

The owner's rules (models.MatchRule) are tried strongest first: by hand, then naming rules, then
ad-account rules; within one method the rule added last wins. The first rule that matches gives
the campaign to its service as a whole. A campaign no rule matches stays unassigned and is
shown to nobody. Only active rules count, and text is compared without regard to case.

apply_rules() is the only thing that writes Campaign.service: run it after every import and
after every change to a rule. preview() shows what a rule would move before it is saved.
"""

from datetime import datetime, timezone

from django.db.models.functions import Lower

from .models import Campaign, MatchRule, MetricRow

STRONGEST_FIRST = (MatchRule.MANUAL, MatchRule.NAME, MatchRule.ACCOUNT)
# Where a naming rule looks when it isn't the campaign's own name: a column of the campaign's rows.
ROW_COLUMNS = {MatchRule.AD_GROUP: "ad_group_name", MatchRule.AD: "ad_name", MatchRule.URL: "final_url"}
NEWEST = datetime.max.replace(tzinfo=timezone.utc)


def fold(text):
    """Text ready to compare: upper and lower case count as the same."""
    return (text or "").strip().casefold()


def same_ad_account(one, other):
    """Two sources of the same ad account (say a CSV upload and the script that took over)."""
    return one.pk == other.pk or bool(one.account_id) and (one.platform, one.account_id) == (other.platform, other.account_id)


class Rules:
    """The active rules in the order they are tried, loaded once for a whole batch of campaigns.

    `candidate` is a rule as it would be after saving (new, edited or switched off): it takes
    the place of its saved self. `picked` are the campaigns ticked for a by-hand candidate that
    isn't saved yet."""

    def __init__(self, candidate=None, picked=None):
        rules = list(MatchRule.objects.filter(is_active=True).select_related("service", "source"))
        ticked = {}
        through = MatchRule.campaigns.through.objects.filter(matchrule__in=[r.pk for r in rules if r.method == MatchRule.MANUAL])
        for rule_id, campaign_id in through.values_list("matchrule_id", "campaign_id"):
            ticked.setdefault(rule_id, set()).add(campaign_id)
        for rule in rules:
            rule.ticked = ticked.get(rule.pk, set())

        if candidate is not None:
            rules = [rule for rule in rules if rule.pk != candidate.pk]
            if candidate.is_active:
                if picked is not None:
                    candidate.ticked = {campaign.pk for campaign in picked}
                elif candidate.pk and candidate.method == MatchRule.MANUAL:
                    candidate.ticked = set(candidate.campaigns.values_list("pk", flat=True))
                else:
                    candidate.ticked = set()
                rules.append(candidate)

        # Newest first (a rule not saved yet is the newest of all), then strongest method first.
        rules.sort(key=lambda rule: (rule.created_at or NEWEST, rule.pk or float("inf")), reverse=True)
        rules.sort(key=lambda rule: STRONGEST_FIRST.index(rule.method))
        self.rules = rules
        self.row_values = {}  # column -> {campaign id: the folded values in that campaign's rows}

    def preload(self, campaigns=None):
        """Read the row names the naming rules need in one query per column (all campaigns, or
        the given ones), instead of one query per campaign."""
        columns = {ROW_COLUMNS[rule.field] for rule in self.rules if rule.method == MatchRule.NAME and rule.field in ROW_COLUMNS}
        if not columns:
            return
        rows = MetricRow.objects.all() if campaigns is None else MetricRow.objects.filter(campaign__in=campaigns)
        ids = Campaign.objects.values_list("pk", flat=True) if campaigns is None else [campaign.pk for campaign in campaigns]
        for column in columns:
            found = {campaign_id: set() for campaign_id in ids}  # a campaign without rows has no names
            for campaign_id, value in rows.values_list("campaign_id", column).distinct():
                found.setdefault(campaign_id, set()).add(fold(value))
            self.row_values[column] = found

    def values(self, campaign, field):
        """The texts a naming rule on `field` is compared with, for this campaign."""
        if field not in ROW_COLUMNS:
            return {fold(campaign.name)}
        column = ROW_COLUMNS[field]
        known = self.row_values.setdefault(column, {})
        if campaign.pk not in known:
            names = MetricRow.objects.filter(campaign=campaign).values_list(column, flat=True).distinct()
            known[campaign.pk] = {fold(name) for name in names}
        return known[campaign.pk]

    def matches(self, rule, campaign):
        if rule.method == MatchRule.MANUAL:
            return campaign.pk in rule.ticked
        if rule.method == MatchRule.NAME:
            text = fold(rule.text)
            if not text or rule.platform not in (MatchRule.ANY, campaign.source.platform):
                return False  # an empty text would match every campaign there is
            values = self.values(campaign, rule.field)
            if rule.comparison == MatchRule.STARTS_WITH:
                return any(value.startswith(text) for value in values)
            return any(text in value for value in values)
        if rule.method == MatchRule.ACCOUNT:
            return rule.source is not None and same_ad_account(rule.source, campaign.source)
        return False

    def resolve(self, campaign):
        for rule in self.rules:
            if self.matches(rule, campaign):
                return rule.service, rule.method
        return None, ""


def resolve(campaign):
    """The service this campaign belongs to under the saved rules, and the method of the rule
    that decided it ("manual", "name" or "account"); (None, "") when no rule matches."""
    return Rules().resolve(campaign)


def apply_rules(campaigns=None):
    """Give every campaign (or only the given ones) to the service its rules point at, or to
    none. Returns how many campaigns changed. Read campaigns again afterwards: the rows in the
    database are updated, not the objects passed in."""
    queryset = Campaign.objects.select_related("source")
    if campaigns is not None:
        queryset = queryset.filter(pk__in=[campaign.pk for campaign in campaigns])
    found = list(queryset)
    rules = Rules()
    rules.preload(None if campaigns is None else found)

    changed = []
    for campaign in found:
        service, method = rules.resolve(campaign)
        if campaign.service_id != (service.pk if service else None) or campaign.assigned_by != method:
            campaign.service, campaign.assigned_by = service, method
            changed.append(campaign)
    Campaign.objects.bulk_update(changed, ["service", "assigned_by"], batch_size=500)
    return len(changed)


def preview(rule, campaigns=None):
    """What saving this rule would change, without saving anything: a list of
    (campaign, the service it has now, the service it would get), only for campaigns that move.

    The rule may be new and unsaved, an edited copy of a saved one, or one being switched off
    (is_active=False). For a by-hand rule, pass the ticked campaigns as `campaigns`."""
    rules = Rules(candidate=rule, picked=campaigns)
    rules.preload()
    moves = []
    for campaign in Campaign.objects.select_related("source", "service").order_by(Lower("name"), "pk"):
        service, _ = rules.resolve(campaign)
        if campaign.service_id != (service.pk if service else None):
            moves.append((campaign, campaign.service, service))
    return moves
