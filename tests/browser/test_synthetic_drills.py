"""Synthetic control-room drill browser acceptance, disposable CI only."""
import json
import os
import sys
from pathlib import Path
if os.environ.get("CI","").lower()!="true" or os.environ.get("DJANGO_TESTING")!="1":
    raise SystemExit("Refusing browser drill test outside isolated CI.")
if len(sys.argv)!=2:raise SystemExit("Expected isolated fixture.")
fixture=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
origin=fixture["origin"]
if origin!="http://127.0.0.1:3158":raise SystemExit("Non-loopback origin refused.")
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
import django
django.setup()
from django.contrib.auth import get_user_model
from django.db import connections
from operations import models
from isolated_db import assert_isolated_db
from playwright.sync_api import expect,sync_playwright
assert_isolated_db()
demo=models.Organisation.objects.create(name="Synthetic Drill Acceptance",slug="icommand360-demo")
branch=models.Branch.objects.get(organisation=demo,is_head_office=True)
live=models.Organisation.objects.create(name="Non-demo synthetic test",slug="browser-drill-non-demo")
U=get_user_model()
author=U.objects.create_user("browser.drill.author",password=fixture["password"])
reviewer=U.objects.create_user("browser.drill.reviewer",password=fixture["password"])
other=U.objects.create_user("browser.drill.non-demo",password=fixture["password"])
for user,org,b,role in ((author,demo,branch,"operations"),(reviewer,demo,None,"admin"),(other,live,None,"admin")):
    models.AccessGrant.objects.create(user=user,organisation=org,branch=b,role=role)
org_id=demo.pk;branch_id=branch.pk;live_id=live.pk
before={m.__name__:m.objects.count() for m in (models.Incident,models.ControlRoomCase,models.ShiftAssignment,models.Payment)}
connections.close_all()
def enter(browser,user):
    context=browser.new_context(viewport={"width":1400,"height":960},timezone_id="Africa/Accra")
    page=context.new_page()
    page.set_default_timeout(25000)
    page.goto(origin,wait_until="domcontentloaded")
    page.get_by_label("Username",exact=True).fill(user.username)
    page.get_by_label("Password",exact=True).fill(fixture["password"])
    page.get_by_role("button",name="Secure sign in").click()
    nav=page.get_by_role("navigation",name="Primary navigation")
    expect(nav).to_be_attached()
    nav.get_by_role("button",name="Control room command",exact=True).click()
    return context,page
def confirm(page):
    page.get_by_role("alertdialog").get_by_role("button",name="Record",exact=True).click()
root=origin+"/api/v1/control-room/drills/"
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    contexts=[]
    try:
        ctx,page=enter(browser,author);contexts.append(ctx)
        panel=page.get_by_role("region",name="Synthetic operator training")
        panel.get_by_role("button",name="Open training drills",exact=True).click()
        expect(panel.get_by_role("combobox",name="Demo operating branch")).to_have_value(str(branch_id))
        for i,j in enumerate((0,1,2,0)):
            panel.locator(f'input[name="drill-{i}"]').nth(j).check()
        panel.get_by_role("button",name="Submit synthetic practice result",exact=True).click()
        confirm(page)
        expect(panel.get_by_role("status").filter(has_text="4 of 4 decisions correct")).to_be_visible()
        result=page.request.get(root+f"?organisation={org_id}")
        assert result.ok and result.json()["total"]==1
        attempt=result.json()["results"][0]
        assert attempt["score"]==4 and attempt["own"] and not attempt["can_review"]
        expect(panel.get_by_role("button",name="Acknowledge practice",exact=True)).to_have_count(0)
        ctx,manager=enter(browser,reviewer);contexts.append(ctx)
        review=manager.get_by_role("region",name="Synthetic operator training")
        review.get_by_role("button",name="Open training drills",exact=True).click()
        card=review.locator("article").filter(has_text=f"Attempt #{attempt['id']} ·")
        card.get_by_role("button",name="Acknowledge practice",exact=True).click()
        confirm(manager)
        expect(card.get_by_text("4 / 4 · acknowledged",exact=True)).to_be_visible()
        result=manager.request.get(root+f"?organisation={org_id}")
        assert result.ok and result.json()["results"][0]["review_state"]=="acknowledged"
        print("BROWSER_C09_SYNTHETIC_DRILL_REVIEW_PASSED")
        ctx,ordinary=enter(browser,other);contexts.append(ctx)
        result=ordinary.request.get(root+f"?organisation={live_id}")
        assert result.ok and not result.json()["eligible"]
        forbidden=ordinary.request.get(root+f"?organisation={org_id}")
        assert forbidden.ok and not forbidden.json()["eligible"]
        expect(ordinary.get_by_role("region",name="Synthetic operator training")).to_have_count(0)
        print("BROWSER_C09_NON_DEMO_ISOLATION_PASSED")
    finally:
        for ctx in contexts:ctx.close()
        browser.close()
for m in (models.Incident,models.ControlRoomCase,models.ShiftAssignment,models.Payment):
    assert m.objects.count()==before[m.__name__],f"Unexpected live workflow mutation: {m.__name__}"
connections.close_all()
