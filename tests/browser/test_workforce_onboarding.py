"""D06/F06 browser acceptance against the disposable synthetic CI database."""
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

if os.environ.get("CI", "").lower() != "true" or os.environ.get("DJANGO_TESTING") != "1":
    raise SystemExit("Refusing workforce browser acceptance outside isolated CI.")
if len(sys.argv) != 2:
    raise SystemExit("Expected synthetic fixture path.")
fixture=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
origin=fixture["origin"]
if origin!="http://127.0.0.1:3158":
    raise SystemExit("Refusing non-loopback origin.")
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
import django
django.setup()
from django.contrib.auth import get_user_model
from django.db import connections
from django.utils import timezone
from operations.models import Organisation,Branch,Employee,AccessGrant,StaffLeaveReview
from operations.control_room_reporting_views import GHANA
from playwright.sync_api import expect,sync_playwright
from isolated_db import assert_isolated_db
assert_isolated_db()
User=get_user_model()
org=Organisation.objects.create(name="Synthetic Workforce Acceptance",slug="browser-workforce-onboarding")
branch=Branch.objects.get(organisation=org,is_head_office=True)
author=User.objects.create_user("browser.hr.cancellation",password=fixture["password"])
reviewer=User.objects.create_user("browser.company.reviewer",password=fixture["password"])
AccessGrant.objects.create(user=author,organisation=org,branch=branch,role="hr")
AccessGrant.objects.create(user=reviewer,organisation=org,role="admin")
employee=Employee.objects.create(organisation=org,branch=branch,employee_number="HR-BROWSER-01",
    first_name="Synthetic",last_name="Leave Officer",role="guard")
date=timezone.localdate(timezone=GHANA)+timedelta(days=7)
leave=StaffLeaveReview.objects.create(employee=employee,organisation=org,branch=branch,starts_on=date,
    ends_on=date,requested_by=author,state="acknowledged",reviewed_by=reviewer,reviewed_at=timezone.now(),
    review_note="Synthetic prior independent future leave review.")
org_id=org.pk
leave_id=leave.pk
staff_name=employee.full_name
connections.close_all()


def login(browser,user):
    context=browser.new_context(viewport={"width":1400,"height":960},timezone_id="Africa/Accra")
    page=context.new_page()
    page.set_default_timeout(25000)
    page.goto(origin,wait_until="domcontentloaded")
    page.get_by_label("Username",exact=True).fill(user.username)
    page.get_by_label("Password",exact=True).fill(fixture["password"])
    page.get_by_role("button",name="Secure sign in").click()
    expect(page.get_by_role("navigation",name="Primary navigation")).to_be_attached()
    return context,page


def open_leave(page):
    page.get_by_role("navigation",name="Primary navigation").get_by_role("button",name="Workforce",exact=True).click()
    panel=page.get_by_role("region",name="HR workforce review")
    panel.get_by_role("button",name="Leave reviews",exact=True).click()
    card=panel.locator("article").filter(has_text=staff_name)
    expect(card).to_have_count(1)
    return card


def confirm(page):
    page.get_by_role("alertdialog").get_by_role("button",name="Record",exact=True).click()


with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    contexts=[]
    try:
        ctx,requester=login(browser,author);contexts.append(ctx)
        card=open_leave(requester)
        expect(card.get_by_text("Cancellation: none",exact=True)).to_be_visible()
        card.get_by_role("button",name="Request leave cancellation",exact=True).click()
        card.get_by_label("Cancellation rationale",exact=False).fill("Synthetic revised leave plan for browser acceptance.")
        card.get_by_role("button",name="Submit cancellation request",exact=True).click()
        confirm(requester)
        expect(card.get_by_text("Cancellation: pending",exact=False)).to_be_visible()
        expect(card.get_by_role("button",name="Review cancellation",exact=True)).to_have_count(0)
        print("BROWSER_D06_INDEPENDENT_CANCELLATION_REQUEST_PASSED")
        ctx,manager=login(browser,reviewer);contexts.append(ctx)
        card=open_leave(manager)
        card.get_by_role("button",name="Review cancellation",exact=True).click()
        card.get_by_label("Cancellation rationale",exact=False).fill("Independent synthetic cancellation review in Chromium.")
        card.get_by_role("button",name="Approve cancellation",exact=True).click()
        confirm(manager)
        expect(card.get_by_text("Cancellation: cancelled",exact=False)).to_be_visible()
        result=manager.request.get(origin+f"/api/v1/workforce/leave-reviews/?organisation={org_id}")
        assert result.ok
        matches=[r for r in result.json()["results"] if r["id"]==leave_id]
        assert len(matches)==1 and matches[0]["state"]=="cancelled"
        print("BROWSER_D06_INDEPENDENT_CANCELLATION_APPROVAL_PASSED")
        manager.get_by_role("navigation",name="Primary navigation").get_by_role(
            "button",name="Company plan & usage",exact=True).click()
        checklist=manager.get_by_role("region",name="Customer onboarding checklist")
        expect(checklist).to_be_visible()
        for label,state in (("Active head office","Configured"),("Named tenant administrator","Configured"),
                            ("Current reviewed plan","Setup required"),("Independent recovery","Independent review required")):
            item=checklist.locator("article").filter(has=manager.get_by_text(label,exact=True))
            expect(item).to_have_count(1)
            expect(item.get_by_text(state,exact=True)).to_be_visible()
        result=manager.request.get(origin+f"/api/v1/tenant-plans/?organisation={org_id}")
        assert result.ok and result.json()["onboarding"]["production_approved"] is False
        print("BROWSER_F06_ONBOARDING_CHECKLIST_PASSED")
        # The cancelled leave fixture is now operationally clear. The review
        # records readiness only, never employment status or account changes.
        exit_panel=requester.get_by_role("region",name="Staff exit readiness")
        exit_panel.get_by_role("button",name="Open exit register",exact=True).click()
        exit_panel.get_by_role("button",name=staff_name,exact=False).click()
        expect(exit_panel.get_by_text("ready for review",exact=False)).to_be_visible()
        exit_panel.get_by_label("Operational rationale",exact=True).fill("Synthetic operational readiness review requested in Chromium.")
        exit_panel.get_by_role("button",name="Request independent exit review",exact=True).click()
        confirm(requester)
        expect(exit_panel.get_by_text("Assessment date:",exact=False)).to_contain_text("pending")
        manager.get_by_role("navigation",name="Primary navigation").get_by_role("button",name="Workforce",exact=True).click()
        exit_review=manager.get_by_role("region",name="Staff exit readiness")
        exit_review.get_by_role("button",name="Open exit register",exact=True).click()
        exit_review.get_by_role("button",name=staff_name,exact=False).click()
        exit_review.get_by_label("Operational rationale",exact=True).fill("Independent synthetic exit readiness decision.")
        exit_review.get_by_role("button",name="Record reviewed readiness",exact=True).click()
        confirm(manager)
        expect(exit_review.get_by_text("reviewed today",exact=False)).to_be_visible()
        result=manager.request.get(origin+f"/api/v1/workforce/exit-readiness/{employee.pk}/?organisation={org_id}")
        assert result.ok and result.json()["external_approval_required"] is True
        assert result.json()["snapshot"]["employment_status"]=="active"
        print("BROWSER_D06_EXIT_READINESS_PASSED")

        recruitment=requester.get_by_role("region",name="Recruitment and onboarding")
        recruitment.get_by_role("button",name="Open recruitment register",exact=True).click()
        available=requester.request.get(origin+f"/api/v1/workforce/recruitment/?organisation={org_id}&branch={branch.pk}")
        assert available.ok, f"Recruitment branch options returned HTTP {available.status}"
        assert [b["id"] for b in available.json()["branches"]]==[branch.pk]
        selector=recruitment.get_by_role("combobox",name="Recruitment operating branch",exact=True)
        expect(selector).to_be_visible()
        selector.select_option(str(branch.pk))
        recruitment.get_by_label("Internal applicant reference",exact=True).fill("APP-BROWSER-001")
        recruitment.get_by_label("Proposed employee number",exact=True).fill("REC-BROWSER-001")
        recruitment.get_by_label("First name",exact=True).fill("Synthetic")
        recruitment.get_by_label("Last name",exact=True).fill("Recruitment Candidate")
        recruitment.get_by_label("Proposed start date",exact=True).fill((timezone.localdate(timezone=GHANA)+timedelta(days=1)).isoformat())
        recruitment.get_by_label("Recruitment rationale",exact=False).fill("Synthetic candidate application from branch HR.")
        recruitment.get_by_role("button",name="Submit recruitment application",exact=True).click()
        confirm(requester)
        candidate=recruitment.locator("article").filter(has_text="APP-BROWSER-001")
        expect(candidate.get_by_text("pending ·",exact=False)).to_be_visible()
        expect(candidate.get_by_role("button",name="Review application",exact=True)).to_have_count(0)
        review=manager.get_by_role("region",name="Recruitment and onboarding")
        review.get_by_role("button",name="Open recruitment register",exact=True).click()
        candidate=review.locator("article").filter(has_text="APP-BROWSER-001")
        candidate.get_by_role("button",name="Review application",exact=True).click()
        candidate.get_by_label("Independent operational rationale",exact=True).fill("Independent synthetic recruitment decision in Chromium.")
        candidate.get_by_role("button",name="Approve application",exact=True).click()
        confirm(manager)
        expect(candidate.get_by_text("approved ·",exact=False)).to_be_visible()
        expect(review.get_by_text("Employee conversion awaits organizational HR approval.",exact=True)).to_be_visible()
        result=manager.request.get(origin+f"/api/v1/workforce/recruitment/?organisation={org_id}")
        assert result.ok
        cases=[r for r in result.json()["results"] if r["reference"]=="APP-BROWSER-001"]
        assert len(cases)==1 and cases[0]["state"]=="approved" and cases[0]["employee"] is None
        assert cases[0]["can_convert"] is False
        print("BROWSER_D06_RECRUITMENT_APPROVAL_PASSED")

    finally:
        for ctx in contexts:ctx.close()
        browser.close()
