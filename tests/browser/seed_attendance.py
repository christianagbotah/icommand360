"""Synthetic attendance browser acceptance data: isolated SQLite + CI only.

No production or customer database can pass these preconditions.
The fixture password is generated at runtime and never printed.
"""
import json
import os
from pathlib import Path
import secrets
import sys
from datetime import timedelta

if os.environ.get("CI", "").lower() != "true" or os.environ.get("DJANGO_TESTING") != "1":
    raise SystemExit("Refusing to seed attendance browser data outside isolated CI.")
if len(sys.argv) != 2:
    raise SystemExit("Expected one private output fixture path")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
django.setup()

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.utils import timezone
from operations.models import (
    AccessGrant, AttendanceCorrection, Branch, Client, Employee,
    Organisation, Region, Shift, ShiftAssignment, Site,
)

if connection.vendor != "sqlite" or settings.DATABASES["default"]["NAME"] == ":memory:":
    raise SystemExit("Browser acceptance requires an isolated on-disk SQLite database.")
test_db = Path(settings.DATABASES["default"]["NAME"]).resolve()
if not str(test_db).startswith(str(Path(os.environ["RUNNER_TEMP"]).resolve()) + "/"):
    raise SystemExit("Refusing any database outside GitHub's temporary runner directory.")

password = secrets.token_urlsafe(32) + "-BrowserOnly9!"
User = get_user_model()
org = Organisation.objects.create(name="Browser Acceptance Security", slug="browser-acceptance-security")
region = Region.objects.create(organisation=org, code="GA", name="Greater Accra")
accra = Branch.objects.create(organisation=org, code="ACC", name="Accra Test Branch")
takoradi = Branch.objects.create(organisation=org, code="TAK", name="Takoradi Private Branch")
client_a = Client.objects.create(organisation=org, branch=accra, name="Browser Client A")
client_b = Client.objects.create(organisation=org, branch=takoradi, name="Browser Client B")
site_a = Site.objects.create(
    organisation=org, branch=accra, client=client_a, region=region,
    code="BROWSER-ACC", name="Accra Test Post",
)
site_b = Site.objects.create(
    organisation=org, branch=takoradi, client=client_b, region=region,
    code="BROWSER-PRIVATE", name="Private Takoradi Post",
)
retry_site = Site.objects.create(
    organisation=org, branch=accra, client=client_a, region=region,
    code="BROWSER-RETRY", name="Accra Retry Post",
)
guard = User.objects.create_user("browser.attendance.officer", password=password)
supervisor = User.objects.create_user("browser.attendance.supervisor", password=password)
incoming_guard = User.objects.create_user("browser.handover.incoming", password=password)
sibling = User.objects.create_user("browser.attendance.sibling", password=password)
other_guard = User.objects.create_user("browser.attendance.otherofficer", password=password)
for user, branch, role in (
    (guard, accra, "guard"),
    (supervisor, accra, "supervisor"),
    (incoming_guard, accra, "guard"),
    (sibling, takoradi, "supervisor"),
    (other_guard, takoradi, "guard"),
):
    AccessGrant.objects.create(user=user, organisation=org, branch=branch, role=role)
officer_a = Employee.objects.create(
    organisation=org, branch=accra, user=guard,
    employee_number="BROWSER-OFFICER-ACC",
    first_name="Abena", last_name="Acceptance", role="guard",
)
officer_b = Employee.objects.create(
    organisation=org, branch=takoradi, user=other_guard,
    employee_number="BROWSER-OFFICER-TAK",
    first_name="Kofi", last_name="Private", role="guard",
)
now = timezone.now()
start = now - timedelta(hours=2)
end = now + timedelta(hours=6)
shift_a = Shift.objects.create(
    organisation=org, branch=accra, site=site_a, starts_at=start, ends_at=end,
)
shift_b = Shift.objects.create(
    organisation=org, branch=takoradi, site=site_b, starts_at=start, ends_at=end,
)
assignment_a = ShiftAssignment.objects.create(shift=shift_a, employee=officer_a)
handover_incoming_employee = Employee.objects.create(
    organisation=org, branch=accra, user=incoming_guard,
    employee_number="BROWSER-INCOMING-ACC",
    first_name="Akosua", last_name="Incoming", role="guard",
)
handover_incoming_shift = Shift.objects.create(
    organisation=org, branch=accra, site=site_a,
    starts_at=end-timedelta(hours=1), ends_at=end+timedelta(hours=7),
)
ShiftAssignment.objects.create(
    shift=handover_incoming_shift, employee=handover_incoming_employee,
)
retry_outgoing_shift = Shift.objects.create(
    organisation=org, branch=accra, site=retry_site,
    starts_at=now-timedelta(hours=4), ends_at=now+timedelta(hours=1),
)
retry_incoming_shift = Shift.objects.create(
    organisation=org, branch=accra, site=retry_site,
    starts_at=now+timedelta(minutes=30), ends_at=now+timedelta(hours=8),
)
retry_outgoing_assignment = ShiftAssignment.objects.create(
    shift=retry_outgoing_shift, employee=officer_a,
)
retry_incoming_assignment = ShiftAssignment.objects.create(
    shift=retry_incoming_shift, employee=handover_incoming_employee,
)
assignment_b = ShiftAssignment.objects.create(shift=shift_b, employee=officer_b)
# Prepopulate one private sibling-branch request. A manager in Accra must never
# see it or its summary count, even if the URL does not specify a branch.
private = AttendanceCorrection(
    assignment=assignment_b,
    requested_by=other_guard,
    reason="Only this second branch should be allowed to see this attendance claim.",
    proposed_attendance="late",
    proposed_check_in=start + timedelta(minutes=25),
    original_attendance="scheduled",
)
private.full_clean()
private.save()

fixture = {
    "origin": "http://127.0.0.1:3158",
    "password": password,
    "guard": guard.username,
    "incoming_guard": incoming_guard.username,
    "supervisor": supervisor.username,
    "sibling_supervisor": sibling.username,
    "check_in_local": (start + timedelta(minutes=25)).astimezone(
        timezone.get_fixed_timezone(0)
    ).strftime("%Y-%m-%dT%H:%M"),
    "main_site": site_a.name,
    "private_site": site_b.name,
    "retry_site": retry_site.name,
    "retry_outgoing_id": retry_outgoing_assignment.pk,
    "retry_incoming_id": retry_incoming_assignment.pk,
    "officer_name": officer_a.full_name,
}
Path(sys.argv[1]).write_text(json.dumps(fixture), encoding="utf-8")
os.chmod(sys.argv[1], 0o600)
print("SYNTHETIC_CI_SQLITE_FIXTURE_SEEDED_WITHOUT_REAL_CLIENT_DATA")
