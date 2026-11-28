"""
Who is signed in on the client site (analytics.marketian.net), and what they may open.

A client is a core.ClientUser row, never a Django user: nothing here calls django.contrib.auth's
login, so a client can never be staff and a staff session never signs anyone in here. The
session only holds the client's id (key "portal_user") and a fingerprint of their password hash,
so every session of a user ends when their password changes.

reports_for() and get_report_or_404() are the only way a portal view may load a report: they
are what keeps one company's numbers away from another's.
"""

import hashlib
import time
from functools import wraps
from urllib.parse import urlencode

from django.contrib.auth import hashers
from django.core.cache import cache
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.utils.crypto import constant_time_compare, salted_hmac

from core.models import ClientUser, LiveLink, Report, ReportAccess

SESSION_KEY = "portal_user"
HASH_KEY = "portal_user_hash"

# Wrong passwords allowed for one email from one address, and for how long they are remembered.
MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60


# --- What a client may open -------------------------------------------------------

def reports_for(user):
    """The reports this client may open: the shared reports of their own company, and if the
    owner picked reports for this user (ReportAccess), only those. A report of a service or a
    company that was switched off is not among them."""
    reports = Report.objects.filter(
        service__company_id=user.company_id, service__company__is_active=True, service__is_active=True, is_shared=True,
    )
    picked = ReportAccess.objects.filter(user=user)
    if picked.exists():
        reports = reports.filter(pk__in=picked.values("report_id"))
    return reports.select_related("service").order_by("title", "pk")


def get_report_or_404(user, slug):
    """The one way a portal view loads a report. A report of another company, one that is not
    shared and one that does not exist all give the same "not found"."""
    return get_object_or_404(reports_for(user), slug=slug)


# --- Signing in and out -----------------------------------------------------------

def password_fingerprint(user):
    return salted_hmac("portal.auth.session", user.password).hexdigest()


def authenticate(email, password):
    """The active client with this email and password, or None. It never says which part was wrong."""
    user = ClientUser.objects.select_related("company").filter(email=(email or "").strip().lower()).first()
    if user is None:
        # Do the work of a password check anyway, so the answer takes as long as for a real account.
        hashers.make_password(password or "")
        return None
    if not user.check_password(password):
        return None
    if not (user.is_active and user.company.is_active):
        return None
    return user


def login(request, user):
    """Signs the client in under a new session id (so an id someone planted before the sign-in is worthless)."""
    if request.session.get(SESSION_KEY) not in (None, user.pk):
        request.session.flush()  # somebody else's session: nothing of it is carried over
    else:
        request.session.cycle_key()
    request.session[SESSION_KEY] = user.pk
    request.session[HASH_KEY] = password_fingerprint(user)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    request._portal_user = user


def keep_signed_in(request, user):
    """After the client changed their own password: this session goes on under a new id, every
    other session of theirs ends (its fingerprint no longer matches)."""
    request.session.cycle_key()
    request.session[HASH_KEY] = password_fingerprint(user)


def logout(request):
    request.session.flush()
    request._portal_user = None


def current_user(request):
    """The signed-in client, or None. Looked up again on every request, so a user who was
    deactivated, or whose password the owner changed, is out at their next click."""
    if not hasattr(request, "_portal_user"):
        request._portal_user = load_user(request)
    return request._portal_user


def load_user(request):
    user_id = request.session.get(SESSION_KEY)
    if user_id is None:
        return None
    user = ClientUser.objects.select_related("company").filter(pk=user_id, is_active=True, company__is_active=True).first()
    if user is None or not constant_time_compare(request.session.get(HASH_KEY, ""), password_fingerprint(user)):
        request.session.flush()
        return None
    return user


def login_address(request):
    """The login page's address, with the page to come back to after a plain page view."""
    address = reverse("login")
    path = request.get_full_path()
    if request.method == "GET" and path != reverse("home"):
        address += "?" + urlencode({"next": path}, safe="/")
    return address


def client_required(view=None, *, before_password_change=False):
    """Goes on every page behind the login. Signed out: to the login page. A client who still
    has the password the owner set is sent to the profile page until they chose their own
    (only the profile page itself is marked before_password_change=True).

    The view finds the client in request.client_user. Nothing behind the login is kept in a
    browser or proxy cache."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = current_user(request)
            if user is None:
                return redirect(login_address(request))
            if user.must_change_password and not before_password_change:
                return redirect("profile")
            request.client_user = user
            response = view(request, *args, **kwargs)
            add_never_cache_headers(response)
            return response

        return wrapper

    return decorator(view) if view else decorator


# --- Counting wrong passwords -----------------------------------------------------

def now():
    return time.time()


def client_ip(request):
    # Caddy sets X-Forwarded-For itself (it ignores one sent by the browser), so its first entry is the visitor.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")


def failure_key(request, email, what):
    who = f"{what}|{(email or '').strip().lower()}|{client_ip(request)}"
    return "portal-failures-" + hashlib.sha256(who.encode()).hexdigest()


def recent_failures(key):
    oldest = now() - LOCK_SECONDS
    return [moment for moment in cache.get(key, []) if moment > oldest]


def is_locked(request, email, what="login"):
    """True after 5 wrong passwords in 15 minutes for this email from this address. The email
    does not have to exist: an unknown one is counted the same, so a lock tells nothing."""
    return len(recent_failures(failure_key(request, email, what))) >= MAX_FAILURES


def note_failure(request, email, what="login"):
    key = failure_key(request, email, what)
    cache.set(key, recent_failures(key) + [now()], LOCK_SECONDS)


def clear_failures(request, email, what="login"):
    cache.delete(failure_key(request, email, what))


def live_links_for(user):
    """The live links this client may watch: the shared ones of their own company's services.
    A client the owner limited to chosen reports sees only the links of those reports' services."""
    links = LiveLink.objects.filter(
        service__company_id=user.company_id, service__company__is_active=True, service__is_active=True, is_shared=True,
    )
    picked = ReportAccess.objects.filter(user=user)
    if picked.exists():
        links = links.filter(service_id__in=picked.values("report__service_id"))
    return links.select_related("service").order_by("service__title", "label", "slug")
