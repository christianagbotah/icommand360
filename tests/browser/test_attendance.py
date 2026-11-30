"""Real Chromium browser acceptance: login, scoped guard request, independent review.

Runs ONLY against localhost on a GitHub runner and a disposable synthetic database.
No production credentials, database, domain, network side effects or customer data.
"""
import json
import os
import re
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright, expect

if os.environ.get("CI", "").lower() != "true" or os.environ.get("DJANGO_TESTING") != "1":
    raise SystemExit("Refusing browser acceptance outside isolated CI.")
if len(sys.argv) != 2:
    raise SystemExit("Expected private fixture path")
fixture = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
origin = fixture["origin"]
if origin != "http://127.0.0.1:3158":
    raise SystemExit("Refusing non-loopback browser acceptance URL")
artifacts = Path(os.environ.get("BROWSER_UAT_ARTIFACTS", "/tmp/icommand-browser-uat"))
artifacts.mkdir(parents=True, exist_ok=True)


def login(browser, username, mobile=False):
    options = dict(timezone_id="Africa/Accra")
    if mobile:
        options["viewport"] = {"width": 390, "height": 844}
        options["is_mobile"] = True
        options["has_touch"] = True
    else:
        options["viewport"] = {"width": 1400, "height": 960}
    context = browser.new_context(**options)
    page = context.new_page()
    page.set_default_timeout(25000)
    page.goto(origin, wait_until="domcontentloaded", timeout=60000)
    expect(page.get_by_role("heading", name="Welcome back")).to_be_visible()
    page.get_by_label("Username", exact=True).fill(username)
    page.get_by_label("Password", exact=True).fill(fixture["password"])
    page.get_by_role("button", name="Secure sign in").click()
    expect(page.locator('nav[aria-label="Primary navigation"]')).to_be_attached()
    return context, page


def select_menu(page, label, mobile=False):
    if mobile:
        page.get_by_role("button", name="Open menu").click()
    page.get_by_role("navigation", name="Primary navigation").get_by_role(
        "button", name=label, exact=True
    ).click()


def run():
    contexts = []
    pages = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                # Guard: genuine username/password login -> own roster ->
                # claim a timestamp -> explicit confirmation -> pending.
                guard_ctx, guard = login(browser, fixture["guard"])
                contexts.append(guard_ctx)
                pages.append(("guard", guard))
                expect(guard.get_by_role("heading", name="My shifts", exact=True)).to_be_visible()
                own = guard.get_by_role("region", name="Attendance corrections")
                expect(own.get_by_role("heading", name="My attendance correction requests")).to_be_visible()
                main_duty = own.locator(".attendance-corrections-duty").filter(has_text=fixture["main_site"])
                expect(main_duty).to_have_count(1)
                expect(main_duty).to_be_visible()
                main_duty.get_by_role("button", name="Request correction").click()
                own.get_by_label("Claimed status").select_option("late")
                own.get_by_label("Claimed check-in (Ghana time)").fill(fixture["check_in_local"])
                own.get_by_label("Reason", exact=True).fill(
                    "The shift terminal was offline and the check-in needs independent supervisor review."
                )
                own.get_by_role("button", name="Send for independent review").click()
                guard.get_by_role("alertdialog").get_by_role("button", name="Request review").click()
                expect(own.get_by_role("status").filter(has_text="Request sent.")).to_be_visible()
                expect(own.get_by_text("Review pending")).to_be_visible()
                expect(own.get_by_text("Recorded", exact=True)).to_be_visible()
                print("BROWSER_OFFICER_LOGIN_AND_CORRECTION_SUBMISSION_PASSED")

                # A different branch's supervisor must see their own pending
                # record, not the Accra officer's, before or after approval.
                sibling_ctx, sibling = login(browser, fixture["sibling_supervisor"])
                contexts.append(sibling_ctx)
                pages.append(("sibling", sibling))
                select_menu(sibling, "Attendance corrections")
                scoped_sibling = sibling.get_by_role("region", name="Attendance corrections")
                expect(scoped_sibling.get_by_text(fixture["private_site"])).to_be_visible()
                expect(scoped_sibling.get_by_text(fixture["main_site"])).to_have_count(0)
                print("BROWSER_CROSS_BRANCH_DATA_ISOLATION_PASSED")

                # Branch supervisor with no HQ grant must be able to reach the
                # queue. Only their own branch record is in the results.
                manager_ctx, manager = login(browser, fixture["supervisor"])
                contexts.append(manager_ctx)
                pages.append(("supervisor", manager))
                select_menu(manager, "Attendance corrections")
                reviews = manager.get_by_role("region", name="Attendance corrections")
                expect(reviews.get_by_role("heading", name="Supervisor attendance reviews")).to_be_visible()
                expect(reviews.get_by_text(fixture["main_site"])).to_be_visible()
                expect(reviews.get_by_text(fixture["private_site"])).to_have_count(0)
                reviews.get_by_role("button", name="Approve", exact=True).click()
                reviews.get_by_label("Independent review note").fill(
                    "Compared the site duty register against the written supervisor shift log."
                )
                reviews.get_by_role("button", name="Record decision", exact=True).click()
                manager.get_by_role("alertdialog").get_by_role(
                    "button", name="Record decision"
                ).click()
                expect(reviews.get_by_role("status").filter(
                    has_text="Reviewer decision saved."
                )).to_be_visible()
                reviews.get_by_label("Review filter").select_option("approved")
                expect(reviews.get_by_text(fixture["main_site"])).to_be_visible()
                print("BROWSER_BRANCH_SUPERVISOR_INDEPENDENT_APPROVAL_PASSED")

                # Officer must see the supervisor's decision after refreshing,
                # without a private sibling branch record leaking into view.
                own.get_by_role("button", name="Refresh", exact=True).click()
                expect(own.get_by_text("approved", exact=True)).to_be_visible()
                expect(own.get_by_text(fixture["private_site"])).to_have_count(0)
                print("BROWSER_OFFICER_APPROVAL_VISIBILITY_PASSED")

                # Three-party duty handover via real browser, with no physical
                # custody/attendance/incident side-effects.
                select_menu(guard, "Shift handovers")
                guard_handover = guard.locator(".handover-studio")
                expect(guard_handover.get_by_text("Every change of guard, accounted for.")).to_be_visible()
                guard_handover.get_by_label("Outgoing duty").select_option(index=1)
                guard_handover.get_by_label("Incoming officer").select_option(index=1)
                guard_handover.get_by_label("Outgoing briefing").fill(
                    "North access gate is secured. Incoming officer must verify all sealed patrol keys."
                )
                guard_handover.get_by_role("button", name="Add item").click()
                guard_handover.get_by_label("Item", exact=True).fill("Site radio")
                guard_handover.get_by_role("button", name="Submit handover").click()
                with guard.expect_response(
                    lambda response: response.request.method == "POST"
                    and response.url.endswith("/api/v1/shift-handovers/"),
                    timeout=20000,
                ) as submitted:
                    guard.get_by_role("alertdialog").get_by_role("button", name="Submit for receipt").click()
                submission = submitted.value
                if submission.status != 201:
                    error_detail = submission.json()
                    print("HANDOVER_SUBMISSION_HTTP", submission.status, str(error_detail)[:1200])
                    raise AssertionError("New handover submission returned an error.")
                expect(guard_handover.get_by_role("status").filter(
                    has_text="Handover submitted"
                )).to_be_visible()
                print("BROWSER_SHIFT_HANDOVER_OUTGOING_SUBMISSION_PASSED")

                # Sibling branch must not receive or count an Accra handover.
                select_menu(sibling, "Shift handovers")
                sibling_handover = sibling.locator(".handover-studio")
                expect(sibling_handover.get_by_text(fixture["main_site"])).to_have_count(0)
                print("BROWSER_SHIFT_HANDOVER_CROSS_BRANCH_ISOLATION_PASSED")

                receiver_ctx, receiver = login(browser, fixture["incoming_guard"])
                contexts.append(receiver_ctx)
                pages.append(("incoming_guard", receiver))
                select_menu(receiver, "Shift handovers")
                receiver_handover = receiver.locator(".handover-studio")
                expect(receiver_handover.get_by_text(fixture["main_site"])).to_be_visible()
                receiver_handover.get_by_role("button", name="Acknowledge receipt").click()
                receiver_handover.get_by_label("Written explanation").fill(
                    "I read the briefing and will check the north access gate and key register."
                )
                receiver_handover.get_by_role("button", name="Record decision").click()
                receiver.get_by_role("alertdialog").get_by_role("button", name="Record decision").click()
                expect(receiver_handover.get_by_role("status").filter(
                    has_text="Decision recorded"
                )).to_be_visible()
                print("BROWSER_SHIFT_HANDOVER_INCOMING_ACKNOWLEDGMENT_PASSED")

                select_menu(manager, "Shift handovers")
                supervisor_handover = manager.locator(".handover-studio")
                expect(supervisor_handover.get_by_role(
                    "button", name="Supervisor approve"
                )).to_be_visible()
                supervisor_handover.get_by_role("button", name="Supervisor approve").click()
                supervisor_handover.get_by_label("Written explanation").fill(
                    "I independently reviewed the site log and confirmed the written duty handover."
                )
                supervisor_handover.get_by_role("button", name="Record decision").click()
                manager.get_by_role("alertdialog").get_by_role("button", name="Record decision").click()
                expect(supervisor_handover.locator(".handover-state-approved")).to_be_visible()
                print("BROWSER_SHIFT_HANDOVER_INDEPENDENT_SUPERVISOR_APPROVAL_PASSED")

                # Review the allowlisted, read-only decision timeline. The
                # browser and API share this test account's session cookies.
                supervisor_handover.get_by_role(
                    "button", name="View audited timeline"
                ).click()
                history = supervisor_handover.locator(".handover-audit-events")
                expect(history.get_by_text(
                    "Outgoing officer recorded a handover")).to_be_visible()
                expect(history.get_by_text(
                    "Incoming officer acknowledged the briefing")).to_be_visible()
                expect(history.get_by_text(
                    "Independent supervisor approved the handover")).to_be_visible()
                expect(history.locator("li")).to_have_count(3)
                expect(history.get_by_text(
                    "North access gate is secured.")).to_have_count(0)
                supervisor_handover.get_by_role(
                    "button", name="Close audit history").click()
                print("BROWSER_HANDOVER_AUDIT_HISTORY_REDACTED_PASSED")

                # The restricted 30-day CSV contains tabular metadata only.
                # Normal guards must not be able to download branch registers.
                exported = manager.request.get(
                    origin + "/api/v1/shift-handovers/export/?days=30")
                assert exported.status == 200, (
                    f"Scoped manager handover export: HTTP {exported.status}")
                assert "Handover ID,Organisation ID" in exported.text()
                assert "Site radio" not in exported.text()
                assert "North access gate is secured." not in exported.text()
                assert guard.request.get(
                    origin + "/api/v1/shift-handovers/export/").status == 403
                print("BROWSER_HANDOVER_MANAGER_EXPORT_SCOPE_PASSED")

                # A second fictional security post exercises the rejection,
                # immutable original, and corrected resubmission workflow.
                guard_handover.get_by_role("button", name="Refresh", exact=True).click()
                guard_handover.get_by_label("Outgoing duty").select_option(
                    str(fixture["retry_outgoing_id"]))
                guard_handover.get_by_label("Incoming officer").select_option(
                    str(fixture["retry_incoming_id"]))
                guard_handover.get_by_label("Outgoing briefing").fill(
                    "Initial keys count is under review; a revised briefing may be necessary.")
                guard_handover.get_by_role(
                    "button", name="Submit handover").click()
                with guard.expect_response(
                    lambda response: response.request.method == "POST"
                    and response.url.endswith("/api/v1/shift-handovers/"),
                    timeout=20000
                ) as first_retry_submission:
                    guard.get_by_role("alertdialog").get_by_role(
                        "button", name="Submit for receipt").click()
                assert first_retry_submission.value.status == 201, (
                    first_retry_submission.value.text())
                expect(guard_handover.locator(".handover-case").filter(
                    has_text=fixture["retry_site"]).first).to_be_visible()
                receiver_handover.get_by_role("button", name="Refresh", exact=True).click()
                receiver_handover.get_by_role(
                    "button", name="Dispute handover").click()
                receiver_handover.get_by_label(
                    "Written explanation").fill(
                    "The declared key count is incorrect, so a corrected written handover is required.")
                receiver_handover.get_by_role(
                    "button", name="Record decision").click()
                receiver.get_by_role("alertdialog").get_by_role(
                    "button", name="Record decision").click()
                expect(receiver_handover.locator(
                    ".handover-state-rejected")).to_be_visible()
                print("BROWSER_HANDOVER_INCOMING_DISPUTE_PASSED")

                guard_handover.get_by_role("button", name="Refresh", exact=True).click()
                guard_handover.get_by_label("Outgoing duty").select_option(
                    str(fixture["retry_outgoing_id"]))
                guard_handover.get_by_label("Incoming officer").select_option(
                    str(fixture["retry_incoming_id"]))
                guard_handover.get_by_label("Outgoing briefing").fill(
                    "Corrected briefing: verified the written key count and marked missing items for supervisor review.")
                guard_handover.get_by_role(
                    "button", name="Submit handover").click()
                with guard.expect_response(
                    lambda response: response.request.method == "POST"
                    and response.url.endswith("/api/v1/shift-handovers/"),
                    timeout=20000
                ) as second_retry_submission:
                    guard.get_by_role("alertdialog").get_by_role(
                        "button", name="Submit for receipt").click()
                corrected = second_retry_submission.value
                assert corrected.status == 201, corrected.text()
                corrected_row = corrected.json()["handover"]
                assert corrected_row["prior_rejected_handover_id"] is not None
                expect(guard_handover.get_by_text(
                    "Corrected submission:", exact=False)).to_be_visible()
                expect(guard_handover.locator(
                    ".handover-state-rejected")).to_be_visible()
                print("BROWSER_HANDOVER_CORRECTED_RETRY_PROVENANCE_PASSED")

                receiver_handover.get_by_role("button", name="Refresh", exact=True).click()
                receiver_handover.get_by_role(
                    "button", name="Acknowledge receipt").click()
                receiver_handover.get_by_label(
                    "Written explanation").fill(
                    "I reviewed the corrected written key count and accept the briefing.")
                receiver_handover.get_by_role(
                    "button", name="Record decision").click()
                receiver.get_by_role("alertdialog").get_by_role(
                    "button", name="Record decision").click()
                expect(receiver_handover.get_by_role("status").filter(
                    has_text="Decision recorded"
                )).to_be_visible()
                # Wait for the refreshed corrected case, not a timed sleep or
                # stale notification, before a different session reads it.
                corrected_case = receiver_handover.locator(".handover-case").filter(
                    has=receiver.locator(".handover-case-top").get_by_text(
                        re.compile(rf"HANDOVER #{corrected_row['id']}$")))
                expect(corrected_case.locator(".handover-state-pending_supervisor")).to_be_visible()
                supervisor_handover.get_by_role("button", name="Refresh", exact=True).click()
                supervisor_handover.get_by_role(
                    "button", name="Supervisor approve").click()
                supervisor_handover.get_by_label(
                    "Written explanation").fill(
                    "I independently checked the corrected key register and both shift statements.")
                supervisor_handover.get_by_role(
                    "button", name="Record decision").click()
                manager.get_by_role("alertdialog").get_by_role(
                    "button", name="Record decision").click()
                expect(supervisor_handover.locator(
                    ".handover-state-approved")).to_have_count(2)
                guard_handover.get_by_role("button", name="Refresh", exact=True).click()
                assert guard_handover.get_by_label(
                    "Outgoing duty").locator(
                        f'option[value="{fixture["retry_outgoing_id"]}"]').count() == 0
                print("BROWSER_HANDOVER_APPROVED_RETRY_LOCK_PASSED")

                # Real mobile viewport: sign in and open scoped supervisor
                # review through the collapsible drawer, without lateral scroll.
                mobile_ctx, mobile = login(browser, fixture["supervisor"], mobile=True)
                contexts.append(mobile_ctx)
                pages.append(("mobile", mobile))
                # Closed drawer remains in DOM but is unavailable to keyboard/accessibility navigation.
                nav = mobile.locator('nav[aria-label="Primary navigation"]')
                expect(nav).not_to_be_visible()
                menu = mobile.locator('button[aria-label="Open menu"]')
                menu.click()
                expect(menu).to_have_attribute("aria-expanded", "true")
                close = mobile.get_by_role("button", name="Close menu")
                expect(close).to_be_focused()
                mobile.keyboard.press("Shift+Tab")
                expect(nav.get_by_role("button").last).to_be_focused()
                mobile.keyboard.press("Tab")
                expect(close).to_be_focused()
                mobile.keyboard.press("Escape")
                expect(nav).not_to_be_visible()
                expect(menu).to_be_focused()
                select_menu(mobile, "Attendance corrections", mobile=True)
                mobile_queue = mobile.get_by_role("region", name="Attendance corrections")
                expect(mobile_queue.get_by_role("heading", name="Supervisor attendance reviews")).to_be_visible()
                overflow = mobile.evaluate(
                    "() => document.documentElement.scrollWidth - window.innerWidth"
                )
                if overflow > 3:
                    raise AssertionError(f"Mobile dashboard horizontally overflows viewport by {overflow}px")
                mobile.screenshot(path=str(artifacts / "attendance-mobile-390.png"), full_page=True)
                print("BROWSER_MOBILE_390PX_SUPERVISOR_REVIEW_PASSED")

                # Branch supervisor: mobile handover history must remain
                # navigable with the keyboard and never overflow the viewport.
                select_menu(mobile, "Shift handovers", mobile=True)
                mobile_handover = mobile.locator(".handover-studio")
                expect(mobile_handover.locator(".handover-case")).to_have_count(3)
                history_button = mobile_handover.get_by_role(
                    "button", name="View audited timeline").first
                history_button.focus()
                mobile.keyboard.press("Enter")
                expect(mobile_handover.locator(
                    ".handover-audit-events")).to_be_visible()
                mobile_handover.get_by_role(
                    "button", name="Close audit history").click()
                expect(mobile_handover.locator(
                    ".handover-audit-events")).to_have_count(0)
                mobile_overflow = mobile.evaluate(
                    "() => document.documentElement.scrollWidth - window.innerWidth"
                )
                if mobile_overflow > 3:
                    raise AssertionError(
                        f"Mobile handover register overflows viewport by {mobile_overflow}px")
                mobile.screenshot(
                    path=str(artifacts / "handover-mobile-390.png"), full_page=True)
                print("BROWSER_MOBILE_HANDOVER_REGISTER_KEYBOARD_AND_VIEWPORT_PASSED")
                print("ISOLATED_ATTENDANCE_BROWSER_ACCEPTANCE_COMPLETE")
            finally:
                for ctx in contexts:
                    ctx.close()
                browser.close()
    except Exception:
        for name, page in pages:
            try:
                page.screenshot(path=str(artifacts / f"failure-{name}.png"), full_page=True)
            except Exception:
                pass
        raise


if __name__ == "__main__":
    run()
