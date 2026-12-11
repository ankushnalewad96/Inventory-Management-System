"""
Self sign-up with a free trial, and what happens when the trial ends.

    /signup/        a shop creates its own account (same checks as the admin's
                    "New Retailer Account" form) and gets TRIAL_DAYS free days
    /trial-ended/   shown when a shop's trial / paid period is over

TrialAccessMiddleware sends shops whose time is over to /trial-ended/.
Shops created by the admin have no dates set, so they are never limited.
The admin extends a shop by setting "paid until" (Django admin > Retailers).
"""

import json
import logging
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext
from django.views.decorators.http import require_http_methods

from .models import Retailer
from .shop_services import active_shop_type_choices
from .states import STATE_CHOICES

logger = logging.getLogger("pharma_app")

SIGNUPS_PER_HOUR_PER_IP = 5


def trial_days():
    return int(getattr(settings, "TRIAL_DAYS", 30))


def support_whatsapp():
    """Digits of the WhatsApp number shops can contact (settings / env)."""
    return "".join(ch for ch in str(getattr(settings, "SUPPORT_WHATSAPP", "") or "") if ch.isdigit())


def _client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR", "")) or "unknown"


@require_http_methods(["GET", "POST"])
def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "GET":
        return render(request, "signup.html", {
            "shop_type_choices": active_shop_type_choices(),
            "state_choices": STATE_CHOICES,
            "trial_days": trial_days(),
        })

    # The page always sends the form in the background (JSON answers).
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return redirect("signup")

    # Bots fill every field, people never see this one.
    if request.POST.get("website"):
        return JsonResponse({"success": False, "message": gettext("Please try again.")}, status=400)

    key = f"signup-ip:{_client_ip(request)}"
    attempts = cache.get(key, 0)
    if attempts >= SIGNUPS_PER_HOUR_PER_IP:
        return JsonResponse({"success": False, "message": gettext(
            "Too many sign-ups from this connection. Please try again in an hour.")}, status=429)

    if request.POST.get("accept_terms") != "1":
        return JsonResponse({"success": False, "field": "accept_terms", "message": gettext(
            "Please accept the terms to continue.")}, status=400)

    # Same checks and account creation as the admin's form.
    from .views import _handle_retailer_registration

    response = _handle_retailer_registration(request)
    try:
        data = json.loads(response.content)
    except ValueError:
        data = {}
    if not data.get("success") or not data.get("id"):
        return response

    cache.set(key, attempts + 1, 3600)
    retailer = Retailer.all_objects.select_related("user").get(pk=data["id"])
    retailer.trial_ends_on = timezone.localdate() + timedelta(days=trial_days())
    retailer.save(update_fields=["trial_ends_on", "updated_at"])

    backends = getattr(settings, "AUTHENTICATION_BACKENDS", None) or ["django.contrib.auth.backends.ModelBackend"]
    login(request, retailer.user, backend=backends[0])
    logger.info("Self sign-up: retailer %s (%s), trial until %s", retailer.id, retailer.shop_name, retailer.trial_ends_on)

    return JsonResponse({
        "success": True,
        "redirect": reverse("dashboard"),
        "message": gettext("Welcome! Your free trial runs until %(date)s.") % {
            "date": retailer.trial_ends_on.strftime("%d %b %Y")},
    })


@login_required(login_url="/user-login/")
def trial_ended(request):
    retailer = Retailer.all_objects.filter(user=request.user).first()
    if retailer is None or retailer.access_state != "expired":
        return redirect("dashboard")
    phone = support_whatsapp()
    message = gettext("Hello, I want to continue using %(app)s for my shop %(shop)s (username %(user)s).") % {
        "app": getattr(settings, "APP_DISPLAY_NAME", "DukaanPro"), "shop": retailer.shop_name, "user": request.user.username}
    return render(request, "trial_ended.html", {
        "retailer": retailer,
        "whatsapp_url": f"https://wa.me/{phone}?text={quote(message)}" if phone else "",
        "support_phone": phone,
    })


class TrialAccessMiddleware:
    """
    Shops whose free trial / paid period is over can only reach the
    "trial ended" page (and sign out). The admin is never limited.
    """

    OPEN_PATHS = ("/static/", "/i18n/", "/jsi18n/", "/manifest.webmanifest", "/sw.js", "/offline/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not user.is_superuser and not self._is_open(request.path):
            today = timezone.localdate().isoformat()
            # Shops in good standing are checked once a day; expired ones on every request
            # (so an extension by the admin works at once).
            if request.session.get("access_ok_on") != today:
                retailer = Retailer.all_objects.filter(user=user).only("trial_ends_on", "paid_until").first()
                if retailer is not None and retailer.access_state == "expired":
                    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                        return JsonResponse({"success": False, "message": gettext(
                            "Your free trial has ended. Please contact us to continue.")}, status=402)
                    return redirect("trial_ended")
                request.session["access_ok_on"] = today
        return self.get_response(request)

    def _is_open(self, path):
        if path.startswith(self.OPEN_PATHS):
            return True
        try:
            return path in (reverse("trial_ended"), reverse("user_logout"), reverse("user_login"), reverse("signup"))
        except Exception:   # noqa: BLE001 - URLs not loaded yet
            return False
