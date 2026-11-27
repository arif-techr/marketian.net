from django.conf import settings

from product.hosts import ADMIN

# The small badge next to the logo, and the name in the page title.
PANELS = {ADMIN: ("Admin", "Marketian Admin")}


def product(request):
    panel_name, product_name = PANELS.get(getattr(request, "panel", None), ("Analytics", settings.PRODUCT_NAME))
    return {
        "panel_name": panel_name,
        "product_name": product_name,
        "accounts_url": settings.ACCOUNTS_URL,
    }
