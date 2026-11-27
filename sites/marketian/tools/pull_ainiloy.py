"""Rebuilds core/content/portfolio.json and core/content/covers/ from ainiloy.com, the owner's
other portfolio site (its public API). Run it again when that site changes, then load the result
into this site with `python manage.py load_content --replace`:

    python tools/pull_ainiloy.py

What ainiloy.com has no API for (profile, experience) is written by hand below.
"""

import json
import urllib.request
from pathlib import Path

API = "https://api.ainiloy.com/api/v1"
OUT = Path(__file__).resolve().parent.parent / "core" / "content"

SERVICE_ICONS = {
    "performance-marketing": "megaphone",
    "google-ads": "chart",
    "seo": "search",
    "social-media-marketing": "share",
    "wordpress-woocommerce": "palette",
    "custom-web-development": "code",
    "tracking-analytics-automation": "chart",
}
SKILL_GROUPS = {"frontend": "Frontend", "backend": "Backend", "cms": "WordPress & CMS"}
MARKETING = {
    "Meta Ads", "Google Ads", "TikTok Ads", "LinkedIn Ads", "Google Analytics 4", "Google Tag Manager",
    "Meta Pixel & CAPI", "Looker Studio", "Search Console", "Ahrefs", "Semrush", "Mailchimp",
}

PROFILE = {
    "name": "A.I. Niloy",
    "role": "Full Stack Developer & Digital Marketer",
    "tagline": "A developer who understands marketing, and a marketer who can build.",
    "short_bio": (
        "I plan and run performance campaigns on Meta, Google, TikTok and LinkedIn, set up the tracking that "
        "proves what works, and build the WordPress, WooCommerce and custom websites that turn that traffic "
        "into customers."
    ),
    "about": "\n\n".join([
        "I'm Md. Ariful Islam — A.I. Niloy online — a full stack developer and digital marketer from Rajshahi, "
        "Bangladesh. I build responsive web applications, WordPress and WooCommerce stores, and the APIs and "
        "integrations behind them, and I plan and run the campaigns that bring those sites their visitors.",
        "Most growth problems sit between the ads and the website. Campaigns that send traffic to a page that "
        "does not convert. A store that cannot tell where its customers came from. A pixel that fires on the "
        "wrong event. These gaps open up when marketing and development are handled by people who never talk "
        "to each other.",
        "Since 2021 I have run awareness, engagement and sales campaigns for local brands such as Aura "
        "Bangladesh, Happy Hauls, Dough & Cheez and Bengali Voj. Since 2023 I have worked as a digital "
        "marketing vendor for Super Star Group, running awareness, GDN, sales and engagement campaigns, and "
        "since 2025 for Caltex Astro Engineering Ltd. (Havoline).",
        "Alongside the campaigns I build websites: WordPress and WooCommerce stores for brands like "
        "theaurabd.com, and custom web apps in Django and React such as ainurl.pro, a link shortener with "
        "click analytics and QR codes.",
        "I studied Computer Science and Engineering — a B.Sc at Varendra University (2020 – 2024) and an M.Sc "
        "at Rajshahi University (2024 – 2025) — which is why I am as comfortable reading a stack trace as a "
        "campaign report.",
    ]),
    "email": "hello@ainiloy.com",
    "phone": "+880 1716-389900",
    "whatsapp": "8801716389900",
    "location": "Rajshahi, Bangladesh",
    "available_for_work": True,
    "years_experience": 5,  # running brand campaigns since 2021
}

EXPERIENCE = [
    {
        "title": "Digital Marketing Vendor",
        "organization": "Caltex Astro Engineering Ltd. (Havoline)",
        "period": "2025 — Present",
        "description": (
            "Run digital marketing for the Havoline brand: awareness and engagement campaigns aligned with "
            "business objectives, optimised through data analysis, audience targeting and creative testing, "
            "with brand consistency maintained across every digital platform and material."
        ),
    },
    {
        "title": "Digital Marketing Vendor",
        "organization": "Super Star Group",
        "period": "2023 — Present",
        "description": (
            "Run digital marketing for Super Star Group, one of Bangladesh's leading manufacturers of "
            "electrical products, lighting, cables, fans and home appliances. Execute Awareness, GDN, Sales "
            "and Engagement campaigns aligned with business objectives, optimise performance through data "
            "analysis, audience targeting and creative testing, and keep the brand consistent across all "
            "digital platforms and materials."
        ),
    },
    {
        "title": "Digital Marketing Specialist",
        "organization": "Local brands — Aura Bangladesh, Happy Hauls, Dough & Cheez, Bengali Voj and others",
        "period": "2021 — Present",
        "description": (
            "Plan and run brand awareness and engagement campaigns that improve online visibility and "
            "audience interaction for multiple local businesses, keeping brand messaging consistent and "
            "optimising content strategies across digital platforms to improve engagement performance."
        ),
    },
]


def get(path):
    request = urllib.request.Request(f"{API}/{path}", headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=40) as response:
        return json.load(response)["data"]


def as_list(value):
    """The API sends some lists as JSON text."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return [value] if value.strip() else []
    return value or []


def text(value):
    return (value or "").strip()


def main():
    covers = OUT / "covers"
    covers.mkdir(parents=True, exist_ok=True)

    services = []
    for item in get("services"):
        detail = get(f"services/{item['slug']}")
        services.append({
            "title": item["title"],
            "icon": SERVICE_ICONS.get(item["slug"], "chart"),
            "summary": text(item["short_description"])[:255],
            "description": "\n\n".join(text(p) for p in as_list(detail.get("description")) if text(p)),
            "features": "\n".join(f"{x['title']}: {x['description']}" for x in as_list(detail.get("what_i_do"))),
        })

    projects, clients = [], set()
    for item in get("projects"):
        cover = ""
        if item.get("cover_image"):
            cover = f"{item['slug']}{Path(item['cover_image']).suffix.lower() or '.jpg'}"
            request = urllib.request.Request(item["cover_image"], headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=60) as response:
                (covers / cover).write_bytes(response.read())
        client = text(item.get("client"))
        if client and client.lower() != "personal project":
            clients.add(client.lower())
        projects.append({
            "title": item["title"][:160],
            "slug": item["slug"],
            "category": text(item["category"])[:80],
            "client": client[:120],
            "role": text(item.get("role"))[:120],
            "summary": text(item["short_description"])[:255],
            "overview": text(item.get("description")),
            "challenge": text(item.get("challenge")),
            "solution": "\n\n".join(p for p in [text(item.get("approach")), text(item.get("solution"))] if p),
            "features": "\n".join(text(x) for x in as_list(item.get("features")) if text(x)),
            "results": text(item.get("result")),
            "tags": ", ".join(t["name"] for t in as_list(item.get("technologies")))[:255],
            "live_url": text(item.get("live_url")),
            "featured": bool(item.get("featured")),
            "cover": cover,
        })

    skills = []
    for item in get("technologies"):
        group = SKILL_GROUPS.get(item["category"]) or ("Marketing & analytics" if item["name"] in MARKETING else "Design & tools")
        skills.append({"name": item["name"], "group": group})

    # Brands named in the experience above that have no project page of their own.
    clients |= {"caltex astro engineering ltd. (havoline)", "happy hauls", "dough & cheez", "bengali voj"}
    profile = PROFILE | {"projects_completed": len(projects), "happy_clients": len(clients)}

    data = {"source": "https://ainiloy.com", "profile": profile, "services": services, "projects": projects,
            "skills": skills, "experience": EXPERIENCE}
    (OUT / "portfolio.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(services)} services, {len(projects)} projects, {len(skills)} skills, {len(clients)} clients -> {OUT}")


if __name__ == "__main__":
    main()
