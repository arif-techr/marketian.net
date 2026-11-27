from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from core import matching
from core.models import Campaign, DataSource, MatchRule

from . import factories as make


def name_rule(service, text, field=MatchRule.CAMPAIGN, comparison=MatchRule.CONTAINS, **more):
    return MatchRule.objects.create(service=service, method=MatchRule.NAME, field=field, comparison=comparison, text=text, **more)


def account_rule(service, source, **more):
    return MatchRule.objects.create(service=service, method=MatchRule.ACCOUNT, source=source, **more)


def manual_rule(service, *campaigns, **more):
    rule = MatchRule.objects.create(service=service, method=MatchRule.MANUAL, **more)
    rule.campaigns.set(campaigns)
    return rule


class MatchingTests(TestCase):
    def setUp(self):
        self.ssg = make.service("Super Star Group")
        self.acme = make.service("Acme Ltd")
        self.google = make.source()
        self.fan = make.campaign(self.google, "SSG Fan Sale")
        self.bulb = make.campaign(self.google, "Acme bulbs")

    def service_of(self, campaign):
        campaign.refresh_from_db()
        return campaign.service, campaign.assigned_by

    # --- each method assigns ---------------------------------------------------

    def test_an_ad_account_rule_takes_every_campaign_of_that_account(self):
        other = make.campaign(make.source(account_id="999-000-1111"), "Somebody else")
        account_rule(self.ssg, self.google)
        self.assertEqual(matching.apply_rules(), 2)
        self.assertEqual(self.service_of(self.fan), (self.ssg, "account"))
        self.assertEqual(self.service_of(self.bulb), (self.ssg, "account"))
        self.assertEqual(self.service_of(other), (None, ""))

    def test_an_ad_account_rule_covers_every_source_of_the_same_ad_account(self):
        # The same account fed by a CSV and by the script is still one ad account.
        script = make.source(method=DataSource.SCRIPT)
        from_script = make.campaign(script, "SSG Fan Sale")
        meta_same_number = make.campaign(make.source(platform=DataSource.META), "Meta campaign")
        account_rule(self.ssg, self.google)
        matching.apply_rules()
        self.assertEqual(self.service_of(from_script), (self.ssg, "account"))
        self.assertEqual(self.service_of(meta_same_number), (None, ""))

    def test_a_naming_rule_takes_the_campaigns_whose_name_matches(self):
        name_rule(self.ssg, "SSG")
        matching.apply_rules()
        self.assertEqual(self.service_of(self.fan), (self.ssg, "name"))
        self.assertEqual(self.service_of(self.bulb), (None, ""))

    def test_a_by_hand_rule_takes_the_ticked_campaigns(self):
        manual_rule(self.acme, self.bulb)
        matching.apply_rules()
        self.assertEqual(self.service_of(self.bulb), (self.acme, "manual"))
        self.assertEqual(self.service_of(self.fan), (None, ""))

    def test_resolve_answers_for_one_campaign_without_saving(self):
        name_rule(self.ssg, "ssg")
        self.assertEqual(matching.resolve(self.fan), (self.ssg, "name"))
        self.assertEqual(matching.resolve(self.bulb), (None, ""))
        self.assertEqual(self.service_of(self.fan), (None, ""))

    # --- which rule wins -------------------------------------------------------

    def test_by_hand_beats_a_naming_rule_which_beats_an_ad_account_rule(self):
        third = make.service("Third Co")
        manual_rule(third, self.fan)
        name_rule(self.acme, "SSG")
        account_rule(self.ssg, self.google)
        matching.apply_rules()
        self.assertEqual(self.service_of(self.fan), (third, "manual"))
        self.assertEqual(self.service_of(self.bulb), (self.ssg, "account"))

        MatchRule.objects.filter(method=MatchRule.MANUAL).delete()
        matching.apply_rules()
        self.assertEqual(self.service_of(self.fan), (self.acme, "name"))

    def test_the_order_rules_were_added_in_does_not_change_which_method_wins(self):
        account_rule(self.ssg, self.google)
        name_rule(self.acme, "SSG")
        newest = account_rule(make.service("Third Co"), self.google)
        self.assertEqual(matching.resolve(self.fan), (self.acme, "name"))
        self.assertEqual(matching.resolve(self.bulb), (newest.service, "account"))

    def test_the_newest_rule_wins_within_a_method(self):
        old = name_rule(self.ssg, "Fan")
        new = name_rule(self.acme, "SSG")
        MatchRule.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=3))
        self.assertEqual(matching.resolve(self.fan), (self.acme, "name"))
        # Turn the ages round: the other rule is now the newest.
        MatchRule.objects.filter(pk=new.pk).update(created_at=timezone.now() - timedelta(days=9))
        self.assertEqual(matching.resolve(self.fan), (self.ssg, "name"))

    def test_rules_added_in_the_same_moment_still_have_one_winner(self):
        first = name_rule(self.ssg, "Fan")
        second = name_rule(self.acme, "SSG")
        MatchRule.objects.update(created_at=first.created_at)
        self.assertEqual(matching.resolve(self.fan), (second.service, "name"))

    def test_a_campaign_two_companies_claim_ends_with_exactly_one(self):
        name_rule(self.ssg, "Sale")
        name_rule(self.acme, "SSG")
        account_rule(self.ssg, self.google)
        matching.apply_rules()
        self.assertEqual(self.service_of(self.fan), (self.acme, "name"))
        self.assertEqual(list(self.acme.campaigns.all()), [self.fan])
        self.assertNotIn(self.fan, self.ssg.campaigns.all())
        self.assertEqual(Campaign.objects.filter(name="SSG Fan Sale").count(), 1)

    # --- how a naming rule compares ---------------------------------------------

    def test_starts_with_is_stricter_than_contains(self):
        middle = make.campaign(self.google, "Winter SSG push")
        name_rule(self.ssg, "SSG", comparison=MatchRule.STARTS_WITH)
        matching.apply_rules()
        self.assertEqual(self.service_of(self.fan), (self.ssg, "name"))
        self.assertEqual(self.service_of(middle), (None, ""))

        MatchRule.objects.update(comparison=MatchRule.CONTAINS)
        matching.apply_rules()
        self.assertEqual(self.service_of(middle), (self.ssg, "name"))

    def test_upper_and_lower_case_are_the_same(self):
        shouting = make.campaign(self.google, "SUPER STAR eid offer")
        accents = make.campaign(self.google, "ÉCLAIR launch")
        bangla = make.campaign(self.google, "সুপার স্টার ফ্যান অফার")
        name_rule(self.ssg, "super star")
        name_rule(self.ssg, "éclair", comparison=MatchRule.STARTS_WITH)
        name_rule(self.acme, "স্টার ফ্যান")
        matching.apply_rules()
        self.assertEqual(self.service_of(shouting), (self.ssg, "name"))
        self.assertEqual(self.service_of(accents), (self.ssg, "name"))
        self.assertEqual(self.service_of(bangla), (self.acme, "name"))
        self.assertEqual(self.service_of(self.fan), (None, ""))

    def test_a_rule_can_look_at_the_ad_group_the_ad_or_the_link(self):
        make.row(self.fan, ad_group="Ceiling fans", ad="Video 15s", url="https://superstar.example/fans?utm=1")
        make.row(self.bulb, ad_group="LED bulbs", ad="Banner", url="https://acme.example/bulbs")
        for field, text in ((MatchRule.AD_GROUP, "ceiling"), (MatchRule.AD, "VIDEO"), (MatchRule.URL, "superstar.example")):
            MatchRule.objects.all().delete()
            name_rule(self.ssg, text, field=field)
            matching.apply_rules()
            self.assertEqual(self.service_of(self.fan), (self.ssg, "name"), field)
            self.assertEqual(self.service_of(self.bulb), (None, ""), field)

    def test_a_rule_for_one_platform_leaves_the_other_alone(self):
        meta = make.campaign(make.source(platform=DataSource.META, account_id="act_1"), "SSG reels")
        rule = name_rule(self.ssg, "SSG", platform=DataSource.META)
        matching.apply_rules()
        self.assertEqual(self.service_of(meta), (self.ssg, "name"))
        self.assertEqual(self.service_of(self.fan), (None, ""))

        MatchRule.objects.filter(pk=rule.pk).update(platform=MatchRule.ANY)
        matching.apply_rules()
        self.assertEqual(self.service_of(self.fan), (self.ssg, "name"))

    def test_a_rule_with_no_text_matches_nothing(self):
        name_rule(self.ssg, "")
        name_rule(self.ssg, "   ")
        self.assertEqual(matching.apply_rules(), 0)
        self.assertEqual(self.service_of(self.fan), (None, ""))

    # --- rules that are off, gone or changed --------------------------------------

    def test_an_inactive_rule_is_ignored(self):
        name_rule(self.ssg, "SSG", is_active=False)
        account_rule(self.ssg, self.google, is_active=False)
        manual_rule(self.ssg, self.fan, is_active=False)
        self.assertEqual(matching.apply_rules(), 0)
        self.assertEqual(self.service_of(self.fan), (None, ""))

    def test_a_campaign_no_rule_matches_stays_unassigned(self):
        name_rule(self.ssg, "nothing like this")
        self.assertEqual(matching.apply_rules(), 0)
        self.assertEqual(self.service_of(self.fan), (None, ""))
        self.assertEqual(Campaign.objects.filter(service=None).count(), 2)

    def test_deleting_a_rule_unassigns_its_campaigns(self):
        rule = name_rule(self.ssg, "SSG")
        self.assertEqual(matching.apply_rules(), 1)
        self.assertEqual(matching.apply_rules(), 0)  # nothing new: nothing changes
        rule.delete()
        self.assertEqual(matching.apply_rules(), 1)
        self.assertEqual(self.service_of(self.fan), (None, ""))

    def test_deleting_a_service_leaves_its_campaigns_unassigned(self):
        name_rule(self.ssg, "SSG")
        matching.apply_rules()
        self.ssg.delete()
        matching.apply_rules()
        self.assertEqual(self.service_of(self.fan), (None, ""))

    def test_only_the_given_campaigns_are_looked_at(self):
        name_rule(self.ssg, "s")  # matches both
        self.assertEqual(matching.apply_rules([self.fan]), 1)
        self.assertEqual(self.service_of(self.fan), (self.ssg, "name"))
        self.assertEqual(self.service_of(self.bulb), (None, ""))
        self.assertEqual(matching.apply_rules(Campaign.objects.filter(pk=self.bulb.pk)), 1)
        self.assertEqual(matching.apply_rules([]), 0)

    # --- preview ---------------------------------------------------------------

    def test_preview_lists_what_a_new_rule_would_move_and_saves_nothing(self):
        name_rule(self.ssg, "SSG")
        matching.apply_rules()
        rule = MatchRule(service=self.acme, method=MatchRule.NAME, field=MatchRule.CAMPAIGN, comparison=MatchRule.CONTAINS, text="a")
        moves = matching.preview(rule)
        # "a" is in both names; the new rule is the newest, so it takes the fan campaign from SSG too.
        self.assertEqual(sorted(moves, key=lambda move: move[0].name), [(self.bulb, None, self.acme), (self.fan, self.ssg, self.acme)])
        self.assertIsNone(rule.pk)
        self.assertEqual(MatchRule.objects.count(), 1)
        self.assertEqual(self.service_of(self.fan), (self.ssg, "name"))
        self.assertEqual(self.service_of(self.bulb), (None, ""))

    def test_preview_of_a_weaker_rule_moves_only_what_nothing_stronger_holds(self):
        name_rule(self.ssg, "SSG")
        matching.apply_rules()
        moves = matching.preview(MatchRule(service=self.acme, method=MatchRule.ACCOUNT, source=self.google))
        self.assertEqual(moves, [(self.bulb, None, self.acme)])

    def test_preview_of_a_by_hand_rule_takes_the_ticked_campaigns(self):
        rule = MatchRule(service=self.acme, method=MatchRule.MANUAL)
        self.assertEqual(matching.preview(rule, campaigns=[self.bulb]), [(self.bulb, None, self.acme)])
        self.assertEqual(matching.preview(rule), [])

    def test_preview_of_an_edited_rule_shows_campaigns_leaving_and_arriving(self):
        rule = name_rule(self.ssg, "SSG")
        matching.apply_rules()
        rule.text = "bulbs"
        moves = matching.preview(rule)
        self.assertEqual(sorted(moves, key=lambda move: move[0].name), [(self.bulb, None, self.ssg), (self.fan, self.ssg, None)])
        rule.refresh_from_db()
        self.assertEqual(rule.text, "SSG")

    def test_preview_of_switching_a_rule_off(self):
        rule = name_rule(self.ssg, "SSG")
        matching.apply_rules()
        rule.is_active = False
        self.assertEqual(matching.preview(rule), [(self.fan, self.ssg, None)])

    def test_preview_of_a_rule_that_changes_nothing_is_empty(self):
        rule = name_rule(self.ssg, "SSG")
        matching.apply_rules()
        self.assertEqual(matching.preview(rule), [])
