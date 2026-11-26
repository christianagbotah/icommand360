"""Real Chromium browser acceptance: login, scoped guard request, independent review.

Runs ONLY against localhost on a GitHub runner and a fresh SQLite fixture.
No production credentials, database, domain, network side effects or customer data.
"""
import json
import os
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
    expect(page.get_by_role("navigation", name="Primary navigation")).to_be_attached()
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
                expect(own.get_by_text(fixture["main_site"])).to_be_visible()
                own.get_by_role("button", name="Request correction").click()
                own.get_by_label("Claimed status").select_option("late")
                own.get_by_label("Claimed check-in (local time)").fill(fixture["check_in_local"])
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
                own.get_by_role("button", name="Refresh").click()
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

                # Real mobile viewport: sign in and open scoped supervisor
                # review through the collapsible drawer, without lateral scroll.
                mobile_ctx, mobile = login(browser, fixture["supervisor"], mobile=True)
                contexts.append(mobile_ctx)
                pages.append(("mobile", mobile))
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
