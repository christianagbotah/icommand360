"""Explicitly enabled, tenant-isolated demonstration login.

Never expose demo account passwords or reuse this endpoint for production tenants.
"""
import json
import os

from django.contrib.auth import get_user_model, login
from django.http import JsonResponse, HttpResponseNotFound
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .models import AccessGrant, Organisation

# One opt-in demonstration tenant, and fixed scoped personas. No arbitrary usernames.
DEMO_ORG_SLUG = "icommand360-demo"
DEMO_ROLES = (
    ("demo.hq", "Head-office executive", "executive", None),
    ("demo.accra", "Accra branch manager", "operations", "ACC"),
    ("demo.takoradi", "Takoradi branch manager", "operations", "TAK"),
    ("demo.finance", "Finance officer", "finance", None),
    ("demo.guard", "Security officer", "guard", "ACC"),
    ("demo.supervisor", "Accra response supervisor", "supervisor", "ACC"),
)


def enabled():
    return os.environ.get("ICOMMAND_PUBLIC_DEMO_ENABLED", "0") == "1"


@require_GET
@never_cache
def demo_accounts(request):
    if not enabled():
        return HttpResponseNotFound()
    return JsonResponse({"accounts": [{"username": name, "label": label}
                                      for name, label, _, _ in DEMO_ROLES]})


@require_POST
@csrf_protect
@never_cache
def demo_login(request):
    if not enabled():
        return HttpResponseNotFound()
    try:
        if len(request.body)>16384:
            return JsonResponse({"detail": "Invalid demonstration request."}, status=400)
        data = json.loads(request.body)
    except (ValueError, UnicodeError):
        return JsonResponse({"detail": "Invalid demonstration request."}, status=400)
    username = data.get("username") if isinstance(data, dict) else None
    persona = next((record for record in DEMO_ROLES if record[0] == username), None)
    if persona is None:
        return JsonResponse({"detail": "Choose one of the available demo roles."}, status=400)

    organisation = Organisation.objects.filter(slug=DEMO_ORG_SLUG).first()
    if organisation is None:
        return JsonResponse({"detail": "Demo environment unavailable."}, status=503)
    user = get_user_model().objects.filter(username=username, is_active=True,
                                           is_superuser=False, is_staff=False).first()
    if user is None:
        return JsonResponse({"detail": "Demo account unavailable."}, status=503)
    grants = list(AccessGrant.objects.filter(user=user).select_related("organisation", "branch"))
    if len(grants) != 1:
        return JsonResponse({"detail": "Demo permissions unavailable."}, status=503)
    grant = grants[0]
    _, _, expected_role, branch_code = persona
    if (grant.organisation_id != organisation.id or grant.role != expected_role or
        grant.region_id is not None or grant.client_id is not None or grant.site_id is not None or
        (grant.branch.code if grant.branch_id else None) != branch_code or
        (grant.branch_id is not None and (grant.branch.organisation_id != organisation.id or grant.branch.status != "active"))):
        return JsonResponse({"detail": "Demo permissions unavailable."}, status=503)

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.set_expiry(3600)  # One-hour shared demonstration session.
    return JsonResponse({"ok": True, "demo": True})
