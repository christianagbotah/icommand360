"""Chromium handover register pagination: synthetic data, scoped managers only.

This test runs AFTER the standard officer/supervisor browser acceptance, on the
same disposable GitHub-runner SQLite database. Never run against production.
"""
import json
import os
from pathlib import Path
import sys
from datetime import timedelta

if os.environ.get("CI", "").lower() != "true" or os.environ.get("DJANGO_TESTING") != "1":
    raise SystemExit("Refusing handover pagination test outside isolated CI.")
if len(sys.argv) != 2:
    raise SystemExit("Provide the synthetic CI fixture path.")
fixture = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
origin = fixture.get("origin")
if origin != "http://127.0.0.1:3158":
    raise SystemExit("Refusing non-loopback browser target.")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
django.setup()
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.utils import timezone
from operations.models import Employee, Shift, ShiftAssignment, ShiftHandover, Site
from playwright.sync_api import expect, sync_playwright

if connection.vendor != "sqlite" or settings.DATABASES["default"]["NAME"] == ":memory:":
    raise SystemExit("Refusing non-disposable SQLite database.")
database = Path(settings.DATABASES["default"]["NAME"]).resolve()
temp = Path(os.environ["RUNNER_TEMP"]).resolve()
if not str(database).startswith(str(temp) + "/"):
    raise SystemExit("Refusing database outside GitHub runner temp directory.")

User = get_user_model()
guard = User.objects.get(username=fixture["guard"])
incoming = User.objects.get(username=fixture["incoming_guard"])
outgoing_employee = Employee.objects.get(user=guard)
incoming_employee = Employee.objects.get(user=incoming)
site = Site.objects.get(name=fixture["main_site"])
org_id = site.organisation_id
branch_id = site.branch_id

# The standard E2E creates 2 approved and 1 rejected handovers. Add 24
# separate, archived rejected duties, AFTER the previous E2E has finished,
# so its selectors and normal officer flow remain unaffected.
assert ShiftHandover.objects.filter(status="rejected", branch_id=branch_id).count() == 1
for i in range(24):
    began = timezone.now() - timedelta(days=4 + i)
    outgoing_shift = Shift.objects.create(
        organisation_id=org_id, branch_id=branch_id, site=site,
        starts_at=began, ends_at=began + timedelta(hours=8),
    )
    incoming_shift = Shift.objects.create(
        organisation_id=org_id, branch_id=branch_id, site=site,
        starts_at=began + timedelta(hours=9),
        ends_at=began + timedelta(hours=17),
    )
    outgoing = ShiftAssignment.objects.create(
        shift=outgoing_shift, employee=outgoing_employee,
    )
    incoming_assignment = ShiftAssignment.objects.create(
        shift=incoming_shift, employee=incoming_employee,
    )
    item = ShiftHandover(
        organisation_id=org_id, branch_id=branch_id, site=site,
        outgoing=outgoing, incoming=incoming_assignment, initiated_by=guard,
        receiver=incoming, status="rejected",
        outgoing_summary=f"Synthetic browser pagination handover number {i + 1:02d}.",
        receiver_note="Synthetic incoming officer disputed the handover.",
        received_at=began + timedelta(hours=9),
        incident_snapshot=[], equipment_manifest=[],
    )
    item.full_clean()
    item.save()
    ShiftHandover.objects.filter(pk=item.pk).update(
        created_at=timezone.now() - timedelta(days=1, minutes=i)
    )
assert ShiftHandover.objects.filter(status="rejected", branch_id=branch_id).count() == 25
print("BROWSER_HANDOVER_PAGINATION_FIXTURE_CREATED 25_REJECTED_IN_SINGLE_AUTHORIZED_BRANCH")


def login(browser, username):
    context = browser.new_context(
        viewport={"width": 1400, "height": 960}, timezone_id="Africa/Accra"
    )
    page = context.new_page()
    page.set_default_timeout(25000)
    page.goto(origin, wait_until="domcontentloaded", timeout=60000)
    expect(page.get_by_role("heading", name="Welcome back")).to_be_visible()
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill(fixture["password"])
    page.get_by_role("button", name="Secure sign in").click()
    expect(page.get_by_role("navigation", name="Primary navigation")).to_be_attached()
    page.get_by_role("navigation", name="Primary navigation").get_by_role(
        "button", name="Shift handovers", exact=True
    ).click()
    return context, page


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    contexts = []
    try:
        manager_ctx, manager = login(browser, fixture["supervisor"])
        contexts.append(manager_ctx)
        studio = manager.locator(".handover-studio")
        expect(studio.locator(".handover-case").first).to_be_visible()
        studio.locator(".handover-filters button").filter(
            has_text="Rejected"
        ).click()
        expect(studio.locator(".handover-case")).to_have_count(20)
        pager = studio.locator(".handover-pagination")
        expect(pager).to_contain_text("Showing 1–20 of 25")
        first_page = [
            element.inner_text()
            for element in studio.locator(".handover-case-top").all()
        ]
        pager.get_by_role("button", name="Next").click()
        expect(pager).to_contain_text("Showing 21–25 of 25")
        expect(studio.locator(".handover-case")).to_have_count(5)
        second_page = [
            element.inner_text()
            for element in studio.locator(".handover-case-top").all()
        ]
        assert not set(first_page).intersection(second_page), "Duplicate handover across pages."
        assert len(set(first_page + second_page)) == 25
        assert studio.get_by_role("button", name="Next").is_disabled()
        pager.get_by_role("button", name="Previous").click()
        expect(pager).to_contain_text("Showing 1–20 of 25")
        expect(studio.locator(".handover-case")).to_have_count(20)

        # The same browser's session must also obey the API's exact-count
        # contract and return no duplicate IDs across offsets.
        page_a = manager.request.get(
            origin + "/api/v1/shift-handovers/?status=rejected&limit=20&offset=0"
        )
        page_b = manager.request.get(
            origin + "/api/v1/shift-handovers/?status=rejected&limit=20&offset=20"
        )
        assert page_a.status == 200 and page_b.status == 200
        a, b = page_a.json(), page_b.json()
        assert a["total"] == b["total"] == 25
        assert a["next_offset"] == 20 and b["next_offset"] is None
        ids = [x["id"] for x in a["results"] + b["results"]]
        assert len(ids) == len(set(ids)) == 25
        print("BROWSER_HANDOVER_PAGER_NEXT_PREVIOUS_EXACT_TOTAL_AND_DISTINCT_ROWS_PASSED")

        sibling_ctx, sibling = login(browser, fixture["sibling_supervisor"])
        contexts.append(sibling_ctx)
        sibling_studio = sibling.locator(".handover-studio")
        expect(sibling_studio.locator(".handover-case")).to_have_count(0)
        expect(sibling_studio.get_by_text("25 records")).to_have_count(0)
        scoped = sibling.request.get(
            origin + "/api/v1/shift-handovers/?status=rejected&limit=20"
        )
        assert scoped.status == 200 and scoped.json()["total"] == 0
        print("BROWSER_HANDOVER_PAGINATION_SIBLING_BRANCH_ISOLATION_PASSED")
    finally:
        for context in contexts:
            context.close()
        browser.close()
