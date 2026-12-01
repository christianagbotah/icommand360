from datetime import timedelta
import uuid
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import AccessGrant,AuditEvent,Branch,Client,Invoice,Organisation,Payment,CustomerCreditProposal,JournalEntry


class ReceivableReminderTests(TestCase):
    def setUp(self):
        self.org=Organisation.objects.create(name="Finance training",slug="finance-training")
        self.branch=Branch.objects.create(organisation=self.org,name="Main",code="MAIN")
        self.sibling=Branch.objects.create(organisation=self.org,name="Sibling",code="SIB")
        client=Client.objects.create(organisation=self.org,branch=self.branch,name="Synthetic client")
        today=timezone.localdate()
        self.invoice=Invoice.objects.create(organisation=self.org,branch=self.branch,client=client,
            number="TRAIN-001",issued_on=today-timedelta(days=10),due_on=today-timedelta(days=1),
            subtotal=Decimal("1000.00"),total=Decimal("1000.00"),status="part_paid")
        Payment.objects.create(organisation=self.org,branch=self.branch,invoice=self.invoice,
            reference="TRAIN-PAY",received_on=today,amount=Decimal("250.00"))
        self.user=get_user_model().objects.create_user("finance-training")
        self.other=get_user_model().objects.create_user("finance-sibling")
        AccessGrant.objects.create(user=self.user,organisation=self.org,branch=self.branch,role="finance")
        AccessGrant.objects.create(user=self.other,organisation=self.org,branch=self.sibling,role="finance")
        self.api=APIClient();self.api.force_authenticate(user=self.user)
        self.root="/api/v1/receivables/reminders/"
        self.body={"outstanding":"750.00","due_on":self.invoice.due_on.isoformat(),"note":"Synthetic review of the recorded outstanding balance."}

    def test_scope_and_balance_review_is_idempotent_without_posting(self):
        result=self.api.get(self.root)
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["summary"]["overdue"],1)
        self.assertEqual(result.data["results"][0]["outstanding"],"750.00")
        path=f"{self.root}{self.invoice.pk}/review/"
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.get(self.root).data["total"],0)
        self.assertEqual(self.api.post(path,self.body,format="json").status_code,404)
        self.api.force_authenticate(user=self.user)
        self.assertEqual(self.api.post(path,{**self.body,"outstanding":"749.00"},format="json").status_code,409)
        self.assertEqual(self.api.post(path,self.body,format="json").status_code,201)
        self.assertTrue(self.api.post(path,self.body,format="json").data["replayed"])
        self.assertEqual(AuditEvent.objects.filter(action="receivable_followup_reviewed").count(),1)
        self.assertEqual(Payment.objects.count(),1)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status,"part_paid")
        self.assertTrue(self.api.get(self.root).data["results"][0]["reviewed_today"])

    def test_credit_proposal_replay_and_independent_review(self):
        root="/api/v1/receivables/credit-proposals/"
        body={"invoice":self.invoice.pk,"subtotal":"100.00","tax":"0.00",
              "reason":"Synthetic credit proposal for independent review.","submission_id":str(uuid.uuid4())}
        first=self.api.post(root,body,format="json")
        self.assertEqual(first.status_code,201,first.data)
        pk=first.data["id"]
        self.assertTrue(self.api.post(root,body,format="json").data["replayed"])
        self.assertEqual(self.api.post(root,{**body,"subtotal":"101.00"},format="json").status_code,409)
        self.assertEqual(CustomerCreditProposal.objects.count(),1)
        decision=f"{root}{pk}/decision/"
        review={"action":"review","note":"Independent synthetic head-office review."}
        self.assertEqual(self.api.post(decision,review,format="json").status_code,403)
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.get(root).data["total"],0)
        self.assertEqual(self.api.post(decision,review,format="json").status_code,404)
        hq=get_user_model().objects.create_user("credit-hq-review")
        AccessGrant.objects.create(user=hq,organisation=self.org,role="finance")
        self.api.force_authenticate(user=hq)
        journal_count=JournalEntry.objects.count()
        result=self.api.post(decision,review,format="json")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["state"],"reviewed")
        self.assertFalse(result.data["posted"])
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.total,Decimal("1000.00"))
        self.assertEqual(self.invoice.status,"part_paid")
        self.assertEqual(Payment.objects.count(),1)
        self.assertEqual(JournalEntry.objects.count(),journal_count)
        self.api.force_authenticate(user=self.user)
        self.assertEqual(self.api.post(root,{**body,"submission_id":str(uuid.uuid4()),
            "subtotal":"651.00"},format="json").status_code,409)

    def test_credit_review_refuses_changed_payment_history(self):
        root="/api/v1/receivables/credit-proposals/"
        first=self.api.post(root,{"invoice":self.invoice.pk,"subtotal":"100.00","tax":"0.00",
            "reason":"Synthetic credit request for review.","submission_id":str(uuid.uuid4())},format="json")
        self.assertEqual(first.status_code,201,first.data)
        Payment.objects.create(organisation=self.org,branch=self.branch,invoice=self.invoice,
            reference="TRAIN-PAY-2",received_on=timezone.localdate(),amount=Decimal("25.00"))
        hq=get_user_model().objects.create_user("credit-hq-stale")
        AccessGrant.objects.create(user=hq,organisation=self.org,role="finance")
        self.api.force_authenticate(user=hq)
        path=f"{root}{first.data['id']}/decision/"
        self.assertEqual(self.api.post(path,{"action":"review","note":"Review changed payment history."},format="json").status_code,409)
        self.assertEqual(self.api.post(path,{"action":"reject","note":"Payment history changed; refresh proposal."},format="json").status_code,200)
        self.assertEqual(CustomerCreditProposal.objects.get(pk=first.data["id"]).state,"rejected")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.total,Decimal("1000.00"))
        self.assertEqual(Payment.objects.count(),2)

    def test_inconsistent_payment_or_invoice_is_excluded_and_cannot_be_reviewed(self):
        payment=Payment.objects.get(invoice=self.invoice)
        path=f"{self.root}{self.invoice.pk}/review/"
        for change in ({"branch_id":self.sibling.pk},{"branch_id":None},
                       {"amount":Decimal("-250.00")},{"amount":Decimal("1100.00")}):
            with self.subTest(change=change):
                Payment.objects.filter(pk=payment.pk).update(branch_id=self.branch.pk,amount=Decimal("250.00"))
                Payment.objects.filter(pk=payment.pk).update(**change)
                data=self.api.get(self.root).data
                self.assertEqual(data["total"],0)
                self.assertEqual(data["reconciliation_required"],1)
                self.assertEqual(self.api.post(path,self.body,format="json").status_code,409)
                credit={"invoice":self.invoice.pk,"subtotal":"10.00","tax":"0.00",
                    "reason":"Synthetic reconciliation validation.","submission_id":str(uuid.uuid4())}
                self.assertEqual(self.api.post("/api/v1/receivables/credit-proposals/",credit,format="json").status_code,409)
        Payment.objects.filter(pk=payment.pk).update(branch_id=self.branch.pk,amount=Decimal("250.00"))
        Invoice.objects.filter(pk=self.invoice.pk).update(total=Decimal("999.00"))
        data=self.api.get(self.root).data
        self.assertEqual(data["reconciliation_required"],1)
        self.assertEqual(data["total"],0)
        self.assertEqual(self.api.post(path,{**self.body,"outstanding":"749.00"},format="json").status_code,409)
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.get(self.root).data["reconciliation_required"],0)
        self.assertFalse(AuditEvent.objects.filter(action="receivable_followup_reviewed").exists())

    def test_review_rejects_noncanonical_decimal_notation(self):
        path=f"{self.root}{self.invoice.pk}/review/"
        for amount in ("7.5e2","+750","7_50","750.000"):
            self.assertEqual(self.api.post(path,{**self.body,"outstanding":amount},format="json").status_code,400)

    def test_reviewed_unposted_reservation_released_only_by_third_finance_actor(self):
        root="/api/v1/receivables/credit-proposals/"
        body={"invoice":self.invoice.pk,"subtotal":"700.00","tax":"0.00",
              "reason":"Synthetic reservation subject to independent review.","submission_id":str(uuid.uuid4())}
        first=self.api.post(root,body,format="json")
        self.assertEqual(first.status_code,201,first.data)
        pk=first.data["id"]
        decision=f"{root}{pk}/decision/"
        User=get_user_model()
        reviewer=User.objects.create_user("finance-reservation-reviewer")
        withdrawer=User.objects.create_user("finance-reservation-withdrawer")
        for user in (reviewer,withdrawer):
            AccessGrant.objects.create(user=user,organisation=self.org,role="finance")
        self.api.force_authenticate(user=reviewer)
        self.assertEqual(self.api.post(decision,{"action":"review","note":"Independent synthetic review."},format="json").status_code,200)
        original=CustomerCreditProposal.objects.get(pk=pk)
        release={"action":"withdraw","note":"Release unused reservation after independent reconciliation."}
        self.assertEqual(self.api.post(decision,release,format="json").status_code,403)
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.post(decision,release,format="json").status_code,404)
        self.api.force_authenticate(user=withdrawer)
        result=self.api.post(decision,release,format="json")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["state"],"withdrawn")
        self.assertTrue(self.api.post(decision,release,format="json").data["replayed"])
        self.assertEqual(self.api.post(decision,{**release,"note":"Different attempted withdrawal rationale."},format="json").status_code,409)
        updated=CustomerCreditProposal.objects.get(pk=pk)
        self.assertEqual(updated.reviewed_at,original.reviewed_at)
        self.assertEqual(updated.reviewed_by_id,original.reviewed_by_id)
        self.assertEqual(updated.review_note,original.review_note)
        self.assertEqual(AuditEvent.objects.filter(action="customer_credit_withdrawn").count(),1)
        self.api.force_authenticate(user=self.user)
        self.assertEqual(self.api.post(root,{**body,"submission_id":str(uuid.uuid4())},format="json").status_code,201)
        self.assertEqual(JournalEntry.objects.count(),0)
        self.assertEqual(Payment.objects.count(),1)

    def test_revoked_credit_request_authority_blocks_review_but_allows_rejection(self):
        root="/api/v1/receivables/credit-proposals/"
        first=self.api.post(root,{"invoice":self.invoice.pk,"subtotal":"100.00","tax":"0.00",
            "reason":"Synthetic request pending independent review.","submission_id":str(uuid.uuid4())},format="json")
        self.assertEqual(first.status_code,201,first.data)
        AccessGrant.objects.filter(user=self.user).delete()
        reviewer=get_user_model().objects.create_user("finance-revoked-reviewer")
        AccessGrant.objects.create(user=reviewer,organisation=self.org,role="finance")
        self.api.force_authenticate(user=reviewer)
        path=f"{root}{first.data['id']}/decision/"
        decision={"action":"review","note":"Independent synthetic review."}
        self.assertEqual(self.api.post(path,decision,format="json").status_code,409)
        self.assertEqual(self.api.post(path,{**decision,"action":"reject"},format="json").status_code,200)

    def test_unlinked_reversal_timestamp_requires_reconciliation(self):
        Payment.objects.filter(invoice=self.invoice).update(reversed_at=timezone.now())
        result=self.api.get(self.root)
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["total"],0)
        self.assertEqual(result.data["reconciliation_required"],1)
        self.assertEqual(self.api.post(f"{self.root}{self.invoice.pk}/review/",self.body,format="json").status_code,409)
        credit={"invoice":self.invoice.pk,"subtotal":"10.00","tax":"0.00",
            "reason":"Synthetic credit with unverified reversal.","submission_id":str(uuid.uuid4())}
        self.assertEqual(self.api.post("/api/v1/receivables/credit-proposals/",credit,format="json").status_code,409)


    def test_credit_history_digest_binds_amount_split_and_independent_review(self):
        root="/api/v1/receivables/credit-proposals/"
        body={"invoice":self.invoice.pk,"subtotal":"100.00","tax":"0.00",
            "reason":"Synthetic reservation provenance check.","submission_id":str(uuid.uuid4())}
        result=self.api.post(root,body,format="json")
        self.assertEqual(result.status_code,201,result.data)
        pk=result.data["id"];path=f"{root}{pk}/decision/"
        hq=get_user_model().objects.create_user("credit-provenance-hq")
        AccessGrant.objects.create(user=hq,organisation=self.org,role="finance")
        self.api.force_authenticate(user=hq)
        CustomerCreditProposal.objects.filter(pk=pk).update(reason="Changed synthetic request reason.")
        self.assertEqual(self.api.get(root).data["results"][0]["state"],"reconcile")
        self.assertEqual(self.api.post(path,{"action":"review","note":"Independent review of synthetic request."},format="json").status_code,409)
        CustomerCreditProposal.objects.filter(pk=pk).update(reason=body["reason"])
        self.assertEqual(self.api.post(path,{"action":"review","note":"Independent review of synthetic request."},format="json").status_code,200)
        CustomerCreditProposal.objects.filter(pk=pk).update(state="withdrawn")
        self.api.force_authenticate(user=self.user)
        self.assertEqual(self.api.get(root).data["results"][0]["state"],"reconcile")
        self.assertEqual(self.api.post(root,{**body,"subtotal":"700.00","submission_id":str(uuid.uuid4())},format="json").status_code,409)
        self.assertEqual(CustomerCreditProposal.objects.count(),1)
        self.assertEqual(JournalEntry.objects.count(),0)
