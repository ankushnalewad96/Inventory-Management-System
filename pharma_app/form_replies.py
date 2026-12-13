"""
Answers for forms that the page sends in the background (jss/keep_form.js),
so a mistake shows a message while everything typed stays in the form.
Without the background header the old behaviour is kept (message + redirect).
"""

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, resolve_url


def wants_json(request):
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def form_error(request, message, to, *args, field=None, **kwargs):
    """A mistake in the form: JSON for the page (form kept), else message + redirect."""

    if wants_json(request):
        return JsonResponse({"success": False, "message": str(message), "field": field}, status=400)
    messages.error(request, message)
    return redirect(to, *args, **kwargs)


def form_done(request, to, *args, **kwargs):
    """Saved: where to go next (the success message is already in `messages`)."""

    url = resolve_url(to, *args, **kwargs)
    if wants_json(request):
        return JsonResponse({"success": True, "redirect": url})
    return redirect(url)
