"""Expanded A08-A12 acceptance in real Chromium against isolated synthetic CI.

Run after test_attendance and test_handover_pagination. Never use a live URL
or customer database. Browser clicks and authenticated API checks are distinct.
"""
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

if os.environ.get("CI", "").lower() != "true" or os.environ.get("DJANGO_TESTING") != "1":
    raise SystemExit("Refusing expanded browser acceptance outside isolated CI.")
if len(sys.argv) != 2:
    raise SystemExit("Expected private synthetic fixture path.")
fixture = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
origin = fixture["origin"]
if origin != "http://127.0.0.1:3158":
    raise SystemExit("Refusing non-loopback origin.")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
django.setup()
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.utils import timezone
from operations.models import (
    AccessGrant, Branch, Client, ControlRoomCase, Employee, EquipmentReconciliation,
    HandoverEscalation, Incident, Shift, ShiftAssignment, ShiftHandover,
    Site, SiteEquipment,
)
from operations.handover_reminder_service import scan_handover_reminders
from playwright.sync_api import expect, sync_playwright

from isolated_db import assert_isolated_db
assert_isolated_db()

User = get_user_model()
outgoing_user = User.objects.get(username=fixture["guard"])
incoming_user = User.objects.get(username=fixture["incoming_guard"])
manager_user = User.objects.get(username=fixture["supervisor"])
outgoing_employee = Employee.objects.get(user=outgoing_user)
incoming_employee = Employee.objects.get(user=incoming_user)
old_site = Site.objects.get(name=fixture["main_site"])
site = Site.objects.create(organisation_id=old_site.organisation_id, branch_id=old_site.branch_id,
    client_id=old_site.client_id, region_id=old_site.region_id, code="BROWSER-A13", name="Expanded Acceptance Post")
hq = User.objects.create_user("browser.handover.independent", password=fixture["password"])
AccessGrant.objects.create(user=hq, organisation_id=site.organisation_id, role="operations")
now = timezone.now()
out_shift = Shift.objects.create(organisation_id=site.organisation_id, branch_id=site.branch_id,
    site=site, starts_at=now-timedelta(hours=8), ends_at=now-timedelta(minutes=15))
in_shift = Shift.objects.create(organisation_id=site.organisation_id, branch_id=site.branch_id,
    site=site, starts_at=now-timedelta(minutes=30), ends_at=now+timedelta(hours=7))
outgoing = ShiftAssignment.objects.create(shift=out_shift, employee=outgoing_employee)
incoming = ShiftAssignment.objects.create(shift=in_shift, employee=incoming_employee)
incident = Incident.objects.create(organisation_id=site.organisation_id, branch_id=site.branch_id,
    site=site, reference="A13-SYNTHETIC", title="Synthetic unresolved incident",
    description="Synthetic test only.", severity="medium", status="open", occurred_at=now)
item = SiteEquipment.objects.create(organisation_id=site.organisation_id, branch_id=site.branch_id,
    site=site, tag="A13-RADIO-01", name="Synthetic radio", custodian=outgoing_employee,
    condition="good", registered_by=manager_user)
for n in range(26):
    SiteEquipment.objects.create(organisation_id=site.organisation_id, branch_id=site.branch_id,
        site=site, tag=f"A13-PAGE-{n:02d}", name="Synthetic pagination item",
        custodian=outgoing_employee, condition="good", registered_by=manager_user)

SLOT = "icommand360.handover.encrypted.v1"
SUMMARY = "Synthetic acceptance briefing: this confidential marker must not be stored in plaintext."
PASSPHRASE = "synthetic-browser-draft-only-2026"


def login(browser, username, mobile=False):
    context = browser.new_context(viewport={"width":390,"height":844} if mobile else {"width":1400,"height":960},
                                  timezone_id="Africa/Accra", is_mobile=mobile, has_touch=mobile)
    page = context.new_page()
    page.set_default_timeout(25000)
    page.goto(origin, wait_until="domcontentloaded")
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill(fixture["password"])
    page.get_by_role("button", name="Secure sign in").click()
    expect(page.locator('nav[aria-label="Primary navigation"]')).to_be_attached()
    open_handover(page, mobile)
    return context, page


def open_handover(page, mobile=False):
    if mobile:
        page.get_by_role("button", name="Open menu").click()
    page.get_by_role("navigation", name="Primary navigation").get_by_role(
        "button", name="Shift handovers", exact=True).click()
    expect(page.locator(".handover-studio")).to_be_visible()


def refresh(page):
    page.locator(".handover-hero").get_by_role("button", name="Refresh", exact=True).click()


def post(page, suffix, data):
    cookies = page.context.cookies(origin)
    csrf = next(c["value"] for c in cookies if c["name"] == "csrftoken")
    return page.request.post(origin + "/api/v1/" + suffix, data=data,
        headers={"X-CSRFToken":csrf, "Origin":origin, "Referer":origin + "/"})


def get(page, suffix):
    return page.request.get(origin + "/api/v1/" + suffix)


def dialog(page, name):
    page.get_by_role("alertdialog").get_by_role("button", name=name, exact=True).click()


def card(page, handover_id):
    return page.locator(".handover-case").filter(has=page.locator(".handover-case-top").get_by_text(
        re.compile(rf"HANDOVER #{handover_id}$")))


def db_call(fn):
    """Run ORM assertions outside Playwright's active asyncio loop."""
    def worker():
        try:
            assert_isolated_db()
            return fn()
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(worker).result(timeout=30)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    contexts = []
    try:
        guard_ctx, guard = login(browser, fixture["guard"], mobile=True)
        contexts.append(guard_ctx)
        studio = guard.locator(".handover-studio")
        expect(studio.get_by_label("Set recovery passphrase")).to_be_visible()
        studio.get_by_label("Outgoing duty").select_option(str(outgoing.pk))
        studio.get_by_label("Incoming officer").select_option(str(incoming.pk))
        briefing = studio.get_by_label("Outgoing briefing")
        briefing.fill(SUMMARY)
        assert guard.evaluate("(key)=>sessionStorage.getItem(key)", SLOT) is None
        studio.get_by_label("Set recovery passphrase").fill(PASSPHRASE)
        studio.get_by_role("button", name="Enable encrypted autosave").click()
        expect(studio.get_by_text("Encrypted draft saved in this browser tab.")).to_be_visible()
        envelope = guard.evaluate("(key)=>sessionStorage.getItem(key)", SLOT)
        assert envelope and SUMMARY not in envelope and PASSPHRASE not in envelope
        assert 0 < json.loads(envelope)["expires"] - int(timezone.now().timestamp()*1000) <= 4*3600*1000
        # Closing/reopening the workspace simulates unmount without logging out.
        guard.reload(wait_until="domcontentloaded")
        expect(guard.locator('nav[aria-label="Primary navigation"]')).to_be_attached()
        if not guard.locator(".handover-studio").is_visible():
            open_handover(guard, True)
        studio = guard.locator(".handover-studio")
        expect(studio.get_by_label("Unlock saved draft")).to_be_visible()
        studio.get_by_label("Unlock saved draft").fill("wrong-synthetic-passphrase")
        studio.get_by_role("button", name="Restore encrypted draft").click()
        expect(studio.get_by_text("Unable to unlock draft.", exact=False)).to_be_visible()
        expect(studio.get_by_label("Outgoing briefing")).to_have_value("")
        studio.get_by_label("Unlock saved draft").fill(PASSPHRASE)
        studio.get_by_role("button", name="Restore encrypted draft").click()
        expect(studio.get_by_label("Outgoing briefing")).to_have_value(SUMMARY)
        submit = studio.get_by_role("button", name="Submit handover", exact=True)
        guard_ctx.set_offline(True)
        expect(studio.get_by_text("Offline: keep drafting.", exact=False)).to_be_visible()
        expect(submit).to_be_disabled()
        briefing = studio.get_by_label("Outgoing briefing")
        briefing.fill(SUMMARY + " Offline edit.")
        guard_ctx.set_offline(False)
        expect(submit).to_be_enabled()
        # Accessible dialog must trap Tab and restore focus when cancelled.
        submit.focus()
        guard.keyboard.press("Enter")
        modal = guard.get_by_role("alertdialog")
        expect(modal).to_be_visible()
        expect(modal.get_by_role("button", name="Cancel", exact=True)).to_be_focused()
        guard.keyboard.press("Tab")
        expect(modal.get_by_role("button", name="Submit for receipt")).to_be_focused()
        guard.keyboard.press("Tab")
        expect(modal.get_by_role("button", name="Cancel and close confirmation")).to_be_focused()
        guard.keyboard.press("Shift+Tab")
        expect(modal.get_by_role("button", name="Submit for receipt")).to_be_focused()
        guard.keyboard.press("Escape")
        expect(modal).to_have_count(0)
        expect(submit).to_be_focused()
        assert not db_call(lambda: ShiftHandover.objects.filter(outgoing_id=outgoing.pk).exists())

        # Simulate server commit followed by loss of the HTTP response.
        committed = []
        def drop_response(route):
            if route.request.method != "POST":
                route.continue_()
                return
            response = route.fetch()
            committed.append(response.status)
            route.abort()
        pattern = "**/api/v1/shift-handovers/"
        guard.route(pattern, drop_response)
        submit.click()
        dialog(guard, "Submit for receipt")
        expect(studio.get_by_text("Submission may already have reached the server.", exact=False)).to_be_visible()
        expect(submit).to_be_enabled()
        guard.unroute(pattern, drop_response)
        assert committed == [201], committed
        h = db_call(lambda: ShiftHandover.objects.get(outgoing_id=outgoing.pk))
        assert h.client_submission_id
        submit.click()
        dialog(guard, "Submit for receipt")
        expect(studio.get_by_text("No duplicate created.", exact=False)).to_be_visible()
        assert db_call(lambda: ShiftHandover.objects.filter(outgoing_id=outgoing.pk).count()) == 1
        assert guard.evaluate("(key)=>sessionStorage.getItem(key)", SLOT) is None
        overflow = guard.evaluate("document.documentElement.scrollWidth - innerWidth")
        assert overflow <= 2, f"Mobile handover overflow {overflow}px"
        print("A13_BROWSER_OFFLINE_ENCRYPTION_REPLAY_AND_KEYBOARD_PASSED")

        # Persist a synthetic overdue deadline, then use the real reminder scanner.
        db_call(lambda: ShiftHandover.objects.filter(pk=h.pk).update(receiver_followup_due_at=timezone.now()-timedelta(minutes=1)))
        db_call(scan_handover_reminders)
        assert db_call(scan_handover_reminders) == 0
        receiver_ctx, receiver = login(browser, fixture["incoming_guard"])
        contexts.append(receiver_ctx)
        inbox = receiver.get_by_role("region", name="My handover reminders")
        reminder = inbox.locator("article").filter(has=receiver.get_by_text(f"Handover #{h.pk}", exact=True))
        expect(reminder.get_by_role("button", name="Mark read")).to_be_visible()
        reminder.get_by_role("button", name="Mark read").click()
        expect(reminder.get_by_text("Read", exact=True)).to_be_visible()
        db_call(h.refresh_from_db)
        assert h.status == "pending_receiver"

        manager_ctx, manager = login(browser, fixture["supervisor"])
        contexts.append(manager_ctx)
        sibling_ctx, sibling = login(browser, fixture["sibling_supervisor"])
        contexts.append(sibling_ctx)
        sibling_reminders = get(sibling, "shift-handovers/my-reminders/").json()["results"]
        assert not any(x["handover"] == h.pk for x in sibling_reminders)
        assert get(sibling, f"shift-handovers/{h.pk}/equipment/").status == 404
        assert get(sibling, f"shift-handovers/{h.pk}/escalations/").status == 404

        # A future policy must not rewrite the existing deadline.
        db_call(h.refresh_from_db)
        current_due = h.receiver_followup_due_at
        policy = {"organisation": site.organisation_id, "branch": site.branch_id,
                  "receiver_minutes": 45, "supervisor_minutes": 180,
                  "reason": "Synthetic future handover target review."}
        assert post(sibling, "shift-handovers/followup-policy/", policy).status == 403
        assert post(guard, "shift-handovers/followup-policy/", policy).status == 403
        assert post(manager, "shift-handovers/followup-policy/", {**policy, "branch": None}).status == 403
        saved = post(manager, "shift-handovers/followup-policy/", policy)
        assert saved.status == 200, saved.status
        assert saved.json()["source"] == "branch"
        db_call(h.refresh_from_db)
        assert h.receiver_followup_due_at == current_due
        print("A13_POLICY_SCOPE_AND_IMMUTABLE_EXISTING_DEADLINE_PASSED")

        # Actual escalation and equipment forms from the guard's handover card.
        guard_card = card(guard, h.pk)
        guard_card.get_by_role("button", name="Control-room escalation", exact=True).click()
        guard_card.get_by_label("Existing unresolved incident").select_option(str(incident.pk))
        guard_card.get_by_label("Reason for independent review").fill("Synthetic unresolved incident requires coordination.")
        guard_card.get_by_role("button", name="Request review", exact=True).click()
        dialog(guard, "Submit request")
        expect(guard_card.get_by_text("A13-SYNTHETIC", exact=True)).to_be_visible()
        escalation = db_call(lambda: HandoverEscalation.objects.get(handover_id=h.pk, incident_id=incident.pk))
        assert post(sibling, f"control-room/handover-escalations/{escalation.pk}/review/",
                    {"action":"approve","note":"Unauthorized synthetic sibling decision."}).status == 404
        approved = post(manager, f"control-room/handover-escalations/{escalation.pk}/review/",
                        {"action":"approve","note":"Independent synthetic incident review."})
        assert approved.status == 200, approved.status
        case = db_call(lambda: ControlRoomCase.objects.get(incident_id=incident.pk))
        assert case.state == "queued" and case.assigned_to_id is None

        guard_card.get_by_role("button", name="Tagged equipment reconciliation", exact=True).click()
        guard_card.get_by_label("Registered equipment").select_option(str(item.pk))
        guard_card.get_by_label("Written explanation", exact=True).fill("Synthetic outgoing radio condition report.")
        guard_card.get_by_role("button", name="Record request", exact=True).click()
        dialog(guard, "Record")
        expect(guard_card.get_by_text("A13-RADIO-01", exact=False)).to_be_visible()
        transfer = db_call(lambda: EquipmentReconciliation.objects.get(handover_id=h.pk, equipment_id=item.pk))
        receiver_card = card(receiver, h.pk)
        receiver_card.get_by_role("button", name="Tagged equipment reconciliation", exact=True).click()
        receiver_card.get_by_role("button", name="Report received condition").click()
        receiver_card.get_by_label("Written explanation", exact=True).fill("Synthetic receiver confirms usable radio.")
        receiver_card.get_by_role("button", name="Record receive", exact=True).click()
        dialog(receiver, "Record")
        expect(receiver_card.get_by_text("pending review", exact=False)).to_be_visible()
        decision = post(receiver, f"shift-handovers/{h.pk}/action/",
                        {"action":"acknowledge","note":"Synthetic incoming officer acknowledgment."})
        assert decision.status == 200
        decision = post(manager, f"shift-handovers/{h.pk}/action/",
                        {"action":"approve","note":"Synthetic independent handover approval."})
        assert decision.status == 200
        decision = post(manager, f"equipment/reconciliations/{transfer.pk}/action/",
                        {"action":"approve","note":"Synthetic independent radio reconciliation."})
        assert decision.status == 200
        db_call(item.refresh_from_db)
        assert item.custodian_id == incoming_employee.pk and item.revision == 2
        print("A13_BROWSER_REMINDER_ESCALATION_AND_EQUIPMENT_REPORTS_PASSED")

        # Search/pagination of the register must use actual scoped API data.
        register = manager.get_by_role("region", name="Tagged equipment register")
        register.get_by_role("button", name="Open register").click()
        register.get_by_label("Search equipment").fill("A13-PAGE-")
        expect(register.get_by_text("26 matching items", exact=False)).to_be_visible()
        expect(register.locator(".command-inbox-list article")).to_have_count(25)
        register.get_by_role("button", name="Next", exact=True).click()
        expect(register.locator(".command-inbox-list article")).to_have_count(1)
        register.get_by_role("button", name="Previous", exact=True).click()
        expect(register.locator(".command-inbox-list article")).to_have_count(25)
        register.get_by_label("Search equipment").fill("A13-RADIO-01")
        expect(register.locator(".command-inbox-list article")).to_have_count(1)
        register.get_by_role("button", name="History & recovery").click()
        expect(register.get_by_text("transferred · Handover", exact=False)).to_be_visible()
        assert get(sibling, f"equipment/{item.pk}/history/").status == 404
        print("A13_BROWSER_REGISTER_SEARCH_PAGINATION_HISTORY_AND_ISOLATION_PASSED")
        # Recovery request through manager UI and distinct HQ approval.
        damaged = db_call(lambda: SiteEquipment.objects.create(organisation_id=site.organisation_id,
            branch_id=site.branch_id, site_id=site.pk, tag="A13-FAULTY-01", name="Synthetic faulty torch",
            custodian_id=outgoing_employee.pk, condition="faulty", quarantined=True, registered_by_id=manager_user.pk))
        register.get_by_label("Search equipment").fill("A13-FAULTY-01")
        expect(register.locator(".command-inbox-list article")).to_have_count(1)
        expect(register.get_by_text("A13-FAULTY-01", exact=False)).to_be_visible()
        register.get_by_role("button", name="History & recovery").click()
        recovery_panel = register.get_by_role("region", name="Equipment custody history and recovery")
        recovery_panel.get_by_label("Recovery type").select_option("repaired")
        recovery_panel.get_by_label("Inspection or decision explanation").fill("Synthetic completed repair and function check.")
        recovery_panel.get_by_role("button", name="Request recovery").click()
        dialog(manager, "Submit request")
        expect(recovery_panel.get_by_text("Pending repaired", exact=False)).to_be_visible()
        from operations.models import EquipmentRecovery
        recovery = db_call(lambda: EquipmentRecovery.objects.get(equipment_id=damaged.pk))
        assert post(manager, f"equipment/recoveries/{recovery.pk}/review/",
            {"action":"approve","note":"Synthetic forbidden self-review."}).status == 403
        hq_ctx, head_office = login(browser, hq.username)
        contexts.append(hq_ctx)
        result = post(head_office, f"equipment/recoveries/{recovery.pk}/review/",
            {"action":"approve","note":"Synthetic independent inspection report review."})
        assert result.status == 200, result.status
        db_call(damaged.refresh_from_db)
        assert damaged.condition == "good" and not damaged.quarantined and damaged.revision == 2
        assert damaged.custodian_id == outgoing_employee.pk
        print("A13_BROWSER_RECOVERY_REQUEST_AND_INDEPENDENT_APPROVAL_PASSED")

        # Expired recovery envelope must be discarded on reload, not unlocked.
        expect(studio.get_by_label("Set recovery passphrase")).to_be_visible()
        studio.get_by_label("Set recovery passphrase").fill(PASSPHRASE)
        studio.get_by_role("button", name="Enable encrypted autosave").click()
        expect(studio.get_by_text("Encrypted draft saved in this browser tab.")).to_be_visible()
        guard.evaluate("""key => {
            const value = JSON.parse(sessionStorage.getItem(key));
            value.expires = Date.now() - 1000;
            sessionStorage.setItem(key, JSON.stringify(value));
        }""", SLOT)
        guard.reload(wait_until="domcontentloaded")
        expect(guard.locator('nav[aria-label="Primary navigation"]')).to_be_attached()
        if not guard.locator(".handover-studio").is_visible():
            open_handover(guard, True)
        expect(guard.locator(".handover-studio").get_by_label("Set recovery passphrase")).to_be_visible()
        assert guard.evaluate("(key)=>sessionStorage.getItem(key)", SLOT) is None
        print("A13_BROWSER_EXPIRED_DRAFT_REMOVED_PASSED")

    finally:
        for context in contexts:
            context.close()
        browser.close()
