from django.db import migrations, models

ICONS = [
    ("chart", "Chart / Analytics"),
    ("megaphone", "Megaphone / Ads"),
    ("search", "Search / SEO"),
    ("code", "Code / Development"),
    ("pen", "Pen / Content"),
    ("share", "Share / Social"),
    ("mail", "Mail / Email marketing"),
    ("palette", "Palette / Design"),
    ("whatsapp", "WhatsApp"),
    ("message", "Message / SMS"),
]

SMS = {
    "name": "Marketian SMS",
    "icon": "message",
    "status": "soon",
    "url": "https://sms.marketian.net",
    "tagline": "Bulk SMS for Bangladesh: campaigns, OTP and an SMS API, billed in BDT.",
    "description": (
        "Send campaigns and one-time codes to Bangladeshi numbers from a dashboard or your own "
        "software, with a Bangla-aware composer that shows the cost before you send."
    ),
    "features": (
        "Campaigns to contact groups, with a personal message for every recipient\n"
        "Bangla and English composer with live segment and cost preview\n"
        "Approved sender IDs (masking and non-masking)\n"
        "Delivery reports for every message\n"
        "Prepaid wallet in BDT with VAT invoices\n"
        "REST API with scoped keys and signed webhooks"
    ),
}


def add_sms_and_hide_whatsapp(apps, schema_editor):
    """On a site that already lists its tools: keep WhatsApp off the home page (it stays on the
    Marketing tools page) and add Marketian SMS. A new, empty site gets both from seed_demo."""
    Tool = apps.get_model("core", "Tool")
    Tool.objects.filter(icon="whatsapp").update(show_on_home=False)
    if Tool.objects.exists() and not Tool.objects.filter(url__icontains="sms.marketian.net").exists():
        first = Tool.objects.order_by("order", "name").first()
        Tool.objects.create(order=first.order, **SMS)  # same place as the first tool; names break the tie


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_tool"),
    ]

    operations = [
        migrations.AddField(
            model_name="tool",
            name="show_on_home",
            field=models.BooleanField(default=True, help_text="Also show it on the home page."),
        ),
        migrations.AlterField(
            model_name="tool",
            name="icon",
            field=models.CharField(choices=ICONS, default="chart", max_length=20),
        ),
        migrations.RunPython(add_sms_and_hide_whatsapp, migrations.RunPython.noop),
    ]
