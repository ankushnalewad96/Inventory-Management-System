"""
Installable app (PWA): lets shops add DukaanPro to the phone home screen or
install it on a desktop, where it opens full screen like a normal app.

    /manifest.webmanifest  app name, colours and icons
    /sw.js                 service worker (must sit at the site root to cover every page)
    /offline/              shown when the phone has no internet

The service worker caches the CSS, JS and icons, and one page: New Sale (fresh
from the server when online, the saved copy when offline), so bills can be made
with no internet; jss/offline_sales.js keeps them and sends them later.
"""

from django.conf import settings
from django.shortcuts import render
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET

# Change this when sw.js changes, so phones drop their old cache.
SW_VERSION = "3"


@require_GET
@cache_control(max_age=3600)
def manifest(request):
    return render(
        request,
        "pwa/manifest.webmanifest",
        {"app_name": getattr(settings, "APP_DISPLAY_NAME", "DukaanPro")},
        content_type="application/manifest+json",
    )


@require_GET
@cache_control(no_cache=True)
def service_worker(request):
    response = render(
        request,
        "pwa/sw.js",
        {"sw_version": SW_VERSION},
        content_type="application/javascript",
    )
    response["Service-Worker-Allowed"] = "/"
    return response


@require_GET
def offline(request):
    return render(request, "pwa/offline.html")
