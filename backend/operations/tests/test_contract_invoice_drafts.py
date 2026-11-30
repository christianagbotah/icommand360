from datetime import timedelta
from decimal import Decimal
import uuid
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.contract_billing_math import billing_month
from operations.control_room_reporting_views import GHANA
from operations.models import AccessGrant,AuditEvent,Branch,Client,Contract,Invoice,JournalEntry,Organisation,Payment


class ContractInvoiceDraftTests(TestCase):
    def setUp(self):
        self.today=timezone.localdate(timezone=GHANA)
        previous=self.today.replace(day=1)-timedelta(days=1)
        self.month=previous.strftime("%Y-%m")
        self.start,self.last=billing_month(self.month,self.today)
        self.org=Organisation.objects.create(name="Synthetic billing",slug="synthetic-billing")
        self.branch=Branch.objects.create(organisation=self.org,name="Main",code="BILL")
        sibling=Branch.objects.create(organisation=self.org,name="Sibling",code="SIB")
        client=Client.objects.create(organisation=self.org,branch=self.branch,name="Synthetic client")
        self.contract=Contract.objects.create(organisation=self.org,branch=self.branch,client=client,
            contract_number="BILL-1",title="Synthetic monthly services",signed_on=self.start,
            starts_on=self.start,ends_on=self.today+timedelta(days=120),status="active",
            monthly_value=Decimal("1000.00"))
        User=get_user_model()
        self.author=User.objects.create_user("billing-author")
        self.reviewer=User.objects.create_user("billing-reviewer")
        self.other=User.objects.create_user("billing-sibling")
        for user,branch in ((self.author,self.branch),(self.reviewer,None),(self.other,sibling)):
            AccessGrant.objects.create(user=user,organisation=self.org,branch=branch,role="finance")
        self.api=APIClient();self.api.force_authenticate(user=self.author)
        self.root="/api/v1/receivables/contract-invoice-drafts/"
        self.body={"contract":self.contract.pk,"month":self.month,"tax":"150.00",
            "due_on":(self.today+timedelta(days=30)).isoformat(),"coverage_confirmed":True,
            "reason":"Synthetic prior billing and tax basis independently checked.","submission_id":str(uuid.uuid4())}
        self.decision={"action":"create_draft","note":"Synthetic independent draft and coverage review.","coverage_confirmed":True}

    def propose(self,**changes):
        return self.api.post(self.root,{**self.body,**changes},format="json")

    def decide(self,pk,**changes):
        return self.api.post(f"{self.root}{pk}/decision/",{**self.decision,**changes},format="json")

    def test_monthly_draft_requires_review_and_cannot_duplicate(self):
        first=self.propose();self.assertEqual(first.status_code,201,first.data)
        pk=first.data["id"]
        self.assertEqual(Invoice.objects.count(),0)
        self.assertTrue(self.propose().data["replayed"])
        self.assertEqual(self.propose(submission_id=str(uuid.uuid4())).status_code,409)
        self.assertIn(self.decide(pk).status_code,(403,404))
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.get(self.root,{"month":self.month}).data["contract_count"],0)
        self.assertEqual(self.propose().status_code,404)
        self.api.force_authenticate(user=self.reviewer)
        result=self.decide(pk)
        self.assertEqual(result.status_code,201,result.data)
        self.assertEqual(result.data["state"],"draft_created")
        self.assertTrue(self.decide(pk).data["replayed"])
        invoice=Invoice.objects.get()
        self.assertEqual(invoice.status,"draft")
        self.assertEqual(invoice.total,Decimal("1150.00"))
        self.assertEqual(invoice.contract_id,self.contract.pk)
        self.assertEqual(invoice.currency,"GHS")
        self.api.force_authenticate(user=self.author)
        self.assertEqual(self.propose(submission_id=str(uuid.uuid4())).status_code,409)
        self.assertEqual(AuditEvent.objects.filter(action="contract_invoice_draft_created").count(),1)
        self.assertEqual(Payment.objects.count(),0)
        self.assertEqual(JournalEntry.objects.count(),0)

    def test_stale_or_unapproved_terms_cannot_generate_invoice(self):
        self.assertEqual(self.propose(coverage_confirmed=False).status_code,400)
        first=self.propose();self.assertEqual(first.status_code,201,first.data)
        Contract.objects.filter(pk=self.contract.pk).update(monthly_value=Decimal("1100.00"))
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.decide(first.data["id"],coverage_confirmed=False).status_code,400)
        self.assertEqual(self.decide(first.data["id"]).status_code,409)
        self.assertEqual(self.decide(first.data["id"],action="reject").status_code,200)
        self.api.force_authenticate(user=self.author)
        self.assertEqual(self.propose(submission_id=str(uuid.uuid4())).status_code,201)
        self.assertEqual(Invoice.objects.count(),0)

    def test_legacy_overlap_and_partial_month_require_reconciliation(self):
        Contract.objects.filter(pk=self.contract.pk).update(starts_on=self.start+timedelta(days=1))
        self.assertEqual(self.propose().status_code,409)
        Contract.objects.filter(pk=self.contract.pk).update(starts_on=self.start)
        Invoice.objects.create(organisation=self.org,branch=self.branch,client=self.contract.client,
            contract=self.contract,number="LEGACY-1",issued_on=self.start,due_on=self.last,
            subtotal=Decimal("1000.00"),total=Decimal("1000.00"),status="issued")
        self.assertEqual(self.propose().status_code,409)
        self.assertEqual(Invoice.objects.count(),1)

    def test_explicit_partial_month_proration_and_independent_approval(self):
        Contract.objects.filter(pk=self.contract.pk).update(starts_on=self.start+timedelta(days=1))
        self.assertEqual(self.propose().status_code,409)
        result=self.propose(billing_basis="calendar_days")
        self.assertEqual(result.status_code,201,result.data)
        snap=result.data["snapshot"]
        self.assertEqual(snap["service_days"],(self.last-self.start).days)
        self.assertEqual(snap["billing_basis"],"calendar_days")
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.decide(result.data["id"]).status_code,201)
        invoice=Invoice.objects.get()
        self.assertLess(invoice.subtotal,Decimal("1000.00"))
        self.assertEqual(invoice.tax,Decimal("150.00"))

    def test_scheduler_is_idempotent_and_does_not_generate_invoices(self):
        from django.core.management import call_command
        from django.test import override_settings
        with override_settings(IC_CONTRACT_BILLING_SCHEDULER_ENABLED=False):
            call_command("scan_contract_billing")
        self.assertFalse(AuditEvent.objects.filter(action="contract_billing_due").exists())
        with override_settings(IC_CONTRACT_BILLING_SCHEDULER_ENABLED=True):
            call_command("scan_contract_billing")
            call_command("scan_contract_billing")
        self.assertEqual(AuditEvent.objects.filter(action="contract_billing_due").count(),1)
        result=self.api.get(self.root,{"month":self.month,"contract":self.contract.pk})
        self.assertTrue(result.data["eligible"]["scheduled"])
        scheduled=self.api.get(self.root,{"month":self.month,"scheduled_only":"1"})
        self.assertEqual(scheduled.data["scheduled_count"],1)
        self.assertEqual(scheduled.data["contracts"][0]["id"],self.contract.pk)
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.get(self.root,{"month":self.month,"scheduled_only":"1"}).data["scheduled_count"],0)
        self.assertEqual(Invoice.objects.count(),0)
        self.assertEqual(JournalEntry.objects.count(),0)

    def _prior_reviewed_invoice(self):
        prior_day=self.start+timedelta(days=2)
        earlier=self.start-timedelta(days=1)
        earlier_start=earlier.replace(day=1)
        Contract.objects.filter(pk=self.contract.pk).update(signed_on=earlier_start,starts_on=earlier_start)
        with patch("operations.contract_invoice_draft_views.current_day",return_value=prior_day):
            first=self.propose(month=earlier.strftime("%Y-%m"),due_on=self.last.isoformat())
            self.assertEqual(first.status_code,201,first.data)
            self.api.force_authenticate(user=self.reviewer)
            decision=self.decide(first.data["id"])
            self.assertEqual(decision.status_code,201,decision.data)
        self.api.force_authenticate(user=self.author)
        self.body["submission_id"]=str(uuid.uuid4())
        return first.data["id"],Invoice.objects.get()

    def test_independently_reviewed_other_month_overlap_is_allowed(self):
        self._prior_reviewed_invoice()
        response=self.propose()
        self.assertEqual(response.status_code,201,response.data)

    def test_corrupted_prior_snapshot_cannot_exempt_overlap(self):
        proposal,invoice=self._prior_reviewed_invoice()
        event=AuditEvent.objects.get(pk=proposal)
        changes={**event.changes,"snapshot":{**event.changes["snapshot"],"total":"999.00"}}
        AuditEvent.objects.filter(pk=proposal).update(changes=changes)
        self.assertEqual(self.propose().status_code,409)
        self.assertEqual(Invoice.objects.count(),1)

    def test_duplicate_prior_decision_cannot_exempt_overlap(self):
        self._prior_reviewed_invoice()
        event=AuditEvent.objects.get(action="contract_invoice_draft_created")
        AuditEvent.objects.create(organisation=event.organisation,actor=event.actor,resource=event.resource,
            resource_id=event.resource_id,action=event.action,changes=event.changes)
        self.assertEqual(self.propose().status_code,409)

    def test_scheduler_resumes_older_month_after_rollover(self):
        from operations.management.commands.scan_contract_billing import scan_batch
        from operations.models import ScanCheckpoint
        second=Contract.objects.create(organisation=self.org,branch=self.branch,client=self.contract.client,
            contract_number="BILL-2",title="Second synthetic contract",signed_on=self.start,
            starts_on=self.start,ends_on=self.today+timedelta(days=120),status="active",
            monthly_value=Decimal("900.00"))
        with patch("operations.management.commands.scan_contract_billing.current_day",return_value=self.today):
            self.assertEqual(scan_batch(1),(1,1))
        checkpoint=ScanCheckpoint.objects.get(pk="contract-billing:"+self.month)
        self.assertEqual(checkpoint.cursor,self.contract.pk)
        self.assertEqual(checkpoint.ceiling,second.pk)
        next_day=(self.today.replace(day=1)+timedelta(days=32)).replace(day=1)
        with patch("operations.management.commands.scan_contract_billing.current_day",return_value=next_day):
            self.assertEqual(scan_batch(1),(1,1))
            self.assertEqual(scan_batch(1),(1,1))
        self.assertTrue(AuditEvent.objects.filter(action="contract_billing_due",
            resource_id=f"{second.pk}:{self.month}:scheduled").exists())
        checkpoint.refresh_from_db()
        self.assertEqual(checkpoint.cursor,checkpoint.ceiling)
        self.assertEqual(Invoice.objects.count(),0)
        self.assertEqual(Payment.objects.count(),0)
        self.assertEqual(JournalEntry.objects.count(),0)

    def test_scheduler_rotates_within_twelve_completed_months(self):
        from operations.management.commands.scan_contract_billing import scan_batch
        from operations.models import ScanCheckpoint
        from datetime import date
        index=self.today.year*12+self.today.month-1
        year,month=divmod(index-14,12)
        earlier=date(year,month+1,1)
        Contract.objects.filter(pk=self.contract.pk).update(starts_on=earlier,signed_on=earlier)
        with patch("operations.management.commands.scan_contract_billing.current_day",return_value=self.today):
            for _ in range(13):
                processed,created=scan_batch(1)
                self.assertLessEqual(processed,1)
        months=set(AuditEvent.objects.filter(action="contract_billing_due").values_list("changes__month",flat=True))
        expected=set()
        for age in range(1,13):
            y,m=divmod(index-age,12)
            expected.add(date(y,m+1,1).strftime("%Y-%m"))
        self.assertEqual(months,expected)
        self.assertEqual(AuditEvent.objects.filter(action="contract_billing_due").count(),12)
        self.assertEqual(ScanCheckpoint.objects.get(pk="contract-billing:rotation").cursor,1)
        self.assertEqual(Invoice.objects.count(),0)

    def test_scheduler_failed_batch_does_not_advance_rotation(self):
        from operations.management.commands.scan_contract_billing import scan_batch
        from operations.models import ScanCheckpoint
        with patch("operations.management.commands.scan_contract_billing.make_snapshot",side_effect=RuntimeError("synthetic failure")):
            with self.assertRaises(RuntimeError):
                scan_batch(1)
        self.assertFalse(ScanCheckpoint.objects.filter(pk="contract-billing:rotation").exists())
        self.assertFalse(AuditEvent.objects.filter(action="contract_billing_due").exists())
        self.assertEqual(scan_batch(1),(1,1))
        self.assertEqual(Invoice.objects.count(),0)
