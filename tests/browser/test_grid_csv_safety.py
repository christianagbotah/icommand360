"""Real download acceptance for untrusted record text and exact cedi display."""
import csv
import json
import os
import sys
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
if os.environ.get("CI","").lower()!="true" or os.environ.get("DJANGO_TESTING")!="1":
    raise SystemExit("Refusing CSV test outside isolated CI.")
if len(sys.argv)!=2:raise SystemExit("Expected synthetic fixture.")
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
from operations.contract_invoice_draft_views import current_day
from isolated_db import assert_isolated_db
from playwright.sync_api import expect,sync_playwright
assert_isolated_db()
org=models.Organisation.objects.create(name="Synthetic CSV Acceptance",slug="browser-csv-safety")
branch=models.Branch.objects.get(organisation=org,is_head_office=True)
U=get_user_model()
user=U.objects.create_user("browser.csv.manager",password=fixture["password"])
models.AccessGrant.objects.create(user=user,organisation=org,role="admin")
client=models.Client.objects.create(organisation=org,branch=branch,name='=1+1, "Synthetic Client"')
today=current_day()
models.Invoice.objects.create(organisation=org,branch=branch,client=client,number="CSV-TEST-001",
    issued_on=today,due_on=today+timedelta(days=30),subtotal=Decimal("1200.00"),
    tax=Decimal("34.56"),total=Decimal("1234.56"),status="draft")
connections.close_all()
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    ctx=browser.new_context(viewport={"width":1400,"height":960},timezone_id="Africa/Accra",accept_downloads=True)
    try:
        page=ctx.new_page();page.set_default_timeout(25000)
        page.goto(origin,wait_until="domcontentloaded")
        page.get_by_label("Username",exact=True).fill(user.username)
        page.get_by_label("Password",exact=True).fill(fixture["password"])
        page.get_by_role("button",name="Secure sign in").click()
        nav=page.get_by_role("navigation",name="Primary navigation")
        expect(nav).to_be_attached()
        nav.get_by_role("button",name="Billing & receivables",exact=True).click()
        expect(page.get_by_text("CSV-TEST-001",exact=True)).to_be_visible()
        expect(page.get_by_text("₵1,234.56",exact=True)).to_be_visible()
        with page.expect_download() as download:
            page.get_by_role("button",name="Export visible rows",exact=True).click()
        artifact=download.value
        with artifact.path().open(encoding="utf-8-sig",newline="") as handle:
            rows=list(csv.DictReader(handle))
        row=next(r for r in rows if r["Invoice"]=="CSV-TEST-001")
        assert row["Client"]=="'"+client.name
        assert row["Amount"]=="₵1,234.56"
        assert len(row)==7
        print("BROWSER_E11_GRID_CSV_FORMULA_SAFETY_PASSED")
    finally:
        ctx.close();browser.close()
