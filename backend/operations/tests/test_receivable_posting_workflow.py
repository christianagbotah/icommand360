from datetime import timedelta
from decimal import Decimal
import uuid
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase,override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from operations import models
from operations.contract_billing_math import billing_month
from operations.contract_invoice_draft_views import current_day


@override_settings(IC_RECEIVABLE_POSTING_ENABLED=True)
class ReceivablePostingWorkflowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.today=current_day()
        previous=self.today.replace(day=1)-timedelta(days=1)
        self.month=previous.strftime("%Y-%m")
        start,last=billing_month(self.month,self.today)
        self.org=models.Organisation.objects.create(name="Synthetic receivables",slug="synthetic-ar")
        self.branch=models.Branch.objects.create(organisation=self.org,name="Main",code="AR")
        other=models.Branch.objects.create(organisation=self.org,name="Sibling",code="SIB")
        self.client=models.Client.objects.create(organisation=self.org,branch=self.branch,name="Synthetic customer")
        self.contract=models.Contract.objects.create(organisation=self.org,branch=self.branch,client=self.client,
            contract_number="AR-001",title="Synthetic services",signed_on=start,starts_on=start,
            ends_on=self.today+timedelta(days=120),status="active",monthly_value=Decimal("1000"))
        User=get_user_model()
        self.author=User.objects.create_user("ar-author")
        self.poster=User.objects.create_user("ar-poster")
        self.reverser=User.objects.create_user("ar-reverser")
        self.sibling=User.objects.create_user("ar-sibling")
        for user,branch in ((self.author,self.branch),(self.poster,None),(self.reverser,None),(self.sibling,other)):
            models.AccessGrant.objects.create(user=user,organisation=self.org,branch=branch,role="finance")
        def account(code,name,kind):
            return models.LedgerAccount.objects.create(organisation=self.org,code=code,name=name,type=kind)
        self.ar=account("1100","Trade receivables","asset")
        self.revenue=account("4000","Service revenue","revenue")
        self.tax=account("2250","Tax payable","liability")
        self.bank=account("1010","Bank","asset")
        self.period=models.AccountingPeriod.objects.create(organisation=self.org,month=self.today.replace(day=1),created_by=self.poster)
        self.api=APIClient();self.api.force_authenticate(user=self.author)
        drafts="/api/v1/receivables/contract-invoice-drafts/"
        result=self.api.post(drafts,{"contract":self.contract.pk,"month":self.month,"tax":"150.00",
            "due_on":(self.today+timedelta(days=30)).isoformat(),"reason":"Synthetic billing coverage checked.",
            "coverage_confirmed":True,"submission_id":str(uuid.uuid4())},format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.api.force_authenticate(user=self.poster)
        decision=self.api.post(f"{drafts}{result.data['id']}/decision/",{"action":"create_draft",
            "coverage_confirmed":True,"note":"Independent review of synthetic billing."},format="json")
        self.assertEqual(decision.status_code,201,decision.data)
        self.invoice=models.Invoice.objects.get()
        self.root="/api/v1/receivables/postings/"
        self.decision={"action":"post","evidence_confirmed":True,"note":"Independent synthetic accounting review."}

    def propose(self,kind,reference,**payload):
        self.api.force_authenticate(user=self.author)
        body={"invoice":self.invoice.pk,"kind":kind,"reference":reference,
            "reason":"Synthetic evidence reviewed before posting.","evidence_confirmed":True,
            "submission_id":str(uuid.uuid4()),**payload}
        return self.api.post(self.root,body,format="json")

    def post(self,pk,user=None,**changes):
        self.api.force_authenticate(user=user or self.poster)
        return self.api.post(f"{self.root}{pk}/decision/",{**self.decision,**changes},format="json")

    def issue(self):
        proposal=self.propose("issue","SYNTHETIC-ISSUE",ar=self.ar.pk,revenue=self.revenue.pk,tax_account=self.tax.pk)
        self.assertEqual(proposal.status_code,201,proposal.data)
        self.assertIn(self.post(proposal.data["id"],self.author).status_code,(403,404))
        posted=self.post(proposal.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.assertTrue(self.post(proposal.data["id"]).data["replayed"])
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status,"issued")
        return posted.data

    def test_issue_receipt_reverse_receipt_then_void_balances_to_zero(self):
        issued=self.issue()
        self.assertEqual(models.JournalLine.objects.filter(journal_id=issued["journal"]).count(),3)
        excessive=self.propose("receipt","SYNTHETIC-EXCESS",cash=self.bank.pk,amount="1150.01",received_on=self.today.isoformat())
        self.assertEqual(excessive.status_code,409)
        receipt=self.propose("receipt","SYNTHETIC-BANK-REF",cash=self.bank.pk,amount="400.00",received_on=self.today.isoformat())
        self.assertEqual(receipt.status_code,201,receipt.data)
        posted=self.post(receipt.data["id"])
        self.assertEqual(posted.status_code,200,posted.data)
        self.invoice.refresh_from_db();self.assertEqual(self.invoice.status,"part_paid")
        self.assertEqual(self.propose("reverse_issue","SYNTHETIC-PREMATURE-VOID",source=issued["id"]).status_code,409)
        self.api.force_authenticate(user=self.reverser)
        generic=self.api.post(f"/api/v1/ledger-journals/{posted.data['journal']}/reverse/",
            {"reason":"Attempt to bypass invoice correction","entry_date":self.today.isoformat()},format="json")
        self.assertEqual(generic.status_code,400)
        reverse=self.propose("reverse_receipt","SYNTHETIC-RETURN",source=receipt.data["id"])
        self.assertEqual(reverse.status_code,201,reverse.data)
        self.assertEqual(self.post(reverse.data["id"]).status_code,409)
        result=self.post(reverse.data["id"],self.reverser)
        self.assertEqual(result.status_code,200,result.data)
        payment=models.Payment.objects.get()
        self.assertIsNotNone(payment.reversed_at)
        self.assertEqual(payment.amount,Decimal("400.00"))
        self.invoice.refresh_from_db();self.assertEqual(self.invoice.status,"issued")
        summary=self.api.get(f"/api/v1/client-account/?client_id={self.client.pk}")
        self.assertEqual(Decimal(summary.data["outstanding"]),Decimal("1150.00"))
        void=self.propose("reverse_issue","SYNTHETIC-VOID-APPROVAL",source=issued["id"])
        self.assertEqual(void.status_code,201,void.data)
        final=self.post(void.data["id"],self.reverser)
        self.assertEqual(final.status_code,200,final.data)
        self.invoice.refresh_from_db();self.assertEqual(self.invoice.status,"void")
        trial=self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(trial.status_code,200,trial.data)
        self.assertEqual(trial.data["totals"]["debit"],"0.00")
        self.assertEqual(trial.data["totals"]["credit"],"0.00")
        self.assertEqual(models.JournalEntry.objects.count(),4)
        self.assertEqual(models.Payment.objects.count(),1)

    def test_reversal_read_provenance_rejects_wrong_scope_actor_and_missing_timestamp(self):
        self.issue()
        receipt=self.propose("receipt","SYNTHETIC-REVERSAL-PROVENANCE",cash=self.bank.pk,
            amount="400.00",received_on=self.today.isoformat())
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.post(receipt.data["id"]).status_code,200)
        reverse=self.propose("reverse_receipt","SYNTHETIC-INTEGRITY-REVERSAL",source=receipt.data["id"])
        self.assertEqual(reverse.status_code,201,reverse.data)
        self.assertEqual(self.post(reverse.data["id"],self.reverser).status_code,200)
        from operations.receivable_reminder_views import invalid_amounts_or_reversals,recorded_summary
        payment=models.Payment.objects.get()
        source=models.ReceivableAction.objects.get(pk=receipt.data["id"])
        reversal=models.ReceivableAction.objects.get(pk=reverse.data["id"])
        qs=models.Payment.objects.filter(pk=payment.pk)
        invoices=models.Invoice.objects.filter(pk=self.invoice.pk)
        self.assertFalse(invalid_amounts_or_reversals(qs).exists())
        self.assertEqual(recorded_summary(invoices)["outstanding"],"1150.00")
        sibling=models.Branch.objects.get(organisation=self.org,code="SIB")
        def assert_quarantined():
            self.assertTrue(invalid_amounts_or_reversals(qs).exists())
            summary=recorded_summary(invoices)
            self.assertIsNone(summary["outstanding"])
            self.assertEqual(summary["reconciliation_required"],1)
            self.api.force_authenticate(user=self.reverser)
            account=self.api.get(f"/api/v1/client-account/?client_id={self.client.pk}")
            self.assertEqual(account.status_code,200,account.data)
            self.assertIsNone(account.data["outstanding"])
        for journal in (source.journal,reversal.journal):
            with self.subTest(journal=journal.pk):
                models.JournalEntry.objects.filter(pk=journal.pk).update(branch=sibling)
                assert_quarantined()
                models.JournalEntry.objects.filter(pk=journal.pk).update(branch=self.branch)
        models.ReceivableAction.objects.filter(pk=reversal.pk).update(reviewed_by=self.poster)
        assert_quarantined()
        models.ReceivableAction.objects.filter(pk=reversal.pk).update(reviewed_by=self.reverser)
        models.Payment.objects.filter(pk=payment.pk).update(reversed_at=None)
        assert_quarantined()
        models.Payment.objects.filter(pk=payment.pk).update(reversed_at=payment.reversed_at)
        self.assertFalse(invalid_amounts_or_reversals(qs).exists())
        self.assertEqual(recorded_summary(invoices)["outstanding"],"1150.00")

    def test_all_existing_receipt_journals_are_revalidated_before_new_posting(self):
        self.issue()
        receipt=self.propose("receipt","SYNTHETIC-HISTORIC-RECEIPT",cash=self.bank.pk,
            amount="400.00",received_on=self.today.isoformat())
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.post(receipt.data["id"]).status_code,200)
        prior=models.ReceivableAction.objects.get(pk=receipt.data["id"])
        url=f"/api/v1/receivables/statements/{self.invoice.pk}/"
        self.assertEqual(self.api.get(url).status_code,200)
        line=models.JournalLine.objects.get(journal=prior.journal,line_number=1)
        def assert_blocked():
            self.assertEqual(self.propose("receipt","SYNTHETIC-FOLLOWUP",cash=self.bank.pk,
                amount="50.00",received_on=self.today.isoformat()).status_code,409)
            self.assertEqual(self.api.get(url).status_code,409)
            self.assertEqual(models.Payment.objects.count(),1)
            self.assertEqual(models.JournalEntry.objects.count(),2)
            self.assertEqual(models.ReceivableAction.objects.count(),2)
        models.JournalLine.objects.filter(pk=line.pk).update(debit=Decimal("399.00"))
        assert_blocked()
        models.JournalLine.objects.filter(pk=line.pk).update(debit=line.debit)
        event=models.AuditEvent.objects.get(resource="ReceivableAction",resource_id=str(prior.pk),action="posted")
        models.AuditEvent.objects.filter(pk=event.pk).update(actor=self.reverser)
        assert_blocked()
        models.AuditEvent.objects.filter(pk=event.pk).update(actor=self.poster)
        self.assertEqual(self.api.get(url).status_code,200)
        pending=self.propose("receipt","SYNTHETIC-FOLLOWUP",cash=self.bank.pk,
            amount="50.00",received_on=self.today.isoformat())
        self.assertEqual(pending.status_code,201,pending.data)
        models.AuditEvent.objects.filter(pk=event.pk).update(changes={**event.changes,"branch_id":999999})
        self.assertEqual(self.post(pending.data["id"]).status_code,409)
        self.assertEqual(models.Payment.objects.count(),1)
        self.assertEqual(models.JournalEntry.objects.count(),2)
        models.AuditEvent.objects.filter(pk=event.pk).update(changes=event.changes)
        self.assertEqual(self.post(pending.data["id"]).status_code,200)

    def test_locked_period_disabled_flag_and_sibling_access(self):
        proposal=self.propose("issue","SYNTHETIC-ISSUE",ar=self.ar.pk,revenue=self.revenue.pk,tax_account=self.tax.pk)
        self.assertEqual(proposal.status_code,201,proposal.data)
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get(self.root).data["total"],0)
        self.assertEqual(self.post(proposal.data["id"],self.sibling).status_code,404)
        models.AccountingPeriod.objects.filter(pk=self.period.pk).update(locked_at=timezone.now(),locked_by=self.poster)
        self.assertEqual(self.post(proposal.data["id"]).status_code,409)
        with override_settings(IC_RECEIVABLE_POSTING_ENABLED=False):
            self.assertEqual(self.post(proposal.data["id"]).status_code,409)
        self.assertEqual(models.JournalEntry.objects.count(),0)
        self.invoice.refresh_from_db();self.assertEqual(self.invoice.status,"draft")

    def _creation_history(self):
        created=models.AuditEvent.objects.get(action="contract_invoice_draft_created")
        proposal=models.AuditEvent.objects.get(pk=created.changes["proposal_id"])
        return proposal,created

    def _assert_issuance_blocked(self):
        response=self.propose("issue","SYNTHETIC-ISSUE",ar=self.ar.pk,revenue=self.revenue.pk,tax_account=self.tax.pk)
        self.assertEqual(response.status_code,409,response.data)
        self.assertEqual(models.ReceivableAction.objects.count(),0)
        self.assertEqual(models.JournalEntry.objects.count(),0)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status,"draft")

    def test_issue_rejects_same_actor_draft_review_history(self):
        proposal,created=self._creation_history()
        models.AuditEvent.objects.filter(pk=created.pk).update(actor=proposal.actor)
        self._assert_issuance_blocked()

    def test_issue_rejects_conflicting_historical_decision(self):
        proposal,created=self._creation_history()
        models.AuditEvent.objects.create(organisation=created.organisation,actor=self.reverser,
            resource=created.resource,resource_id=created.resource_id,
            action="contract_invoice_draft_rejected",changes=created.changes)
        self._assert_issuance_blocked()

    def test_issue_revalidates_origin_before_independent_post(self):
        proposal=self.propose("issue","SYNTHETIC-ISSUE",ar=self.ar.pk,revenue=self.revenue.pk,tax_account=self.tax.pk)
        self.assertEqual(proposal.status_code,201,proposal.data)
        prior,created=self._creation_history()
        models.AuditEvent.objects.filter(pk=created.pk).update(changes={**created.changes,"coverage_confirmed":False})
        self.assertEqual(self.post(proposal.data["id"]).status_code,409)
        self.assertEqual(models.JournalEntry.objects.count(),0)
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status,"draft")


    def test_printable_statement_verified_receipts_reversals_and_reservations(self):
        self.issue()
        receipt=self.propose("receipt","SYNTHETIC-STATEMENT-REF",cash=self.bank.pk,amount="400.00",received_on=self.today.isoformat())
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertEqual(self.post(receipt.data["id"]).status_code,200)
        url=f"/api/v1/receivables/statements/{self.invoice.pk}/"
        self.api.force_authenticate(user=self.author)
        credit=self.api.post("/api/v1/receivables/credit-proposals/",{"invoice":self.invoice.pk,"subtotal":"100.00",
            "tax":"0.00","reason":"Synthetic unposted credit reservation.","submission_id":str(uuid.uuid4())},format="json")
        self.assertEqual(credit.status_code,201,credit.data)
        before=models.AuditEvent.objects.count()
        result=self.api.get(url)
        self.assertEqual(result.status_code,200,result.content)
        self.assertContains(result,"₵750.00")
        self.assertContains(result,"₵400.00")
        self.assertContains(result,"₵100.00")
        self.assertContains(result,"Internal finance statement only")
        self.assertEqual(result["Cache-Control"],"private, no-store")
        self.assertEqual(models.AuditEvent.objects.count(),before)
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get(url).status_code,404)
        reverse=self.propose("reverse_receipt","SYNTHETIC-STATEMENT-REV",source=receipt.data["id"])
        self.assertEqual(reverse.status_code,201,reverse.data)
        self.assertEqual(self.post(reverse.data["id"],self.reverser).status_code,200)
        result=self.api.get(url)
        self.assertContains(result,"₵1,150.00")
        self.assertContains(result,"Reversed")
        self.assertContains(result,"Reversal #")

    def test_statement_requires_issued_source_and_rejects_tampered_journal(self):
        url=f"/api/v1/receivables/statements/{self.invoice.pk}/"
        self.assertEqual(self.api.get(url).status_code,409)
        issued=self.issue()
        self.assertEqual(self.api.get(url).status_code,200)
        models.JournalLine.objects.filter(journal_id=issued["journal"],line_number=1).update(debit=Decimal("999.00"))
        self.assertEqual(self.api.get(url).status_code,409)

    def test_statement_escapes_untrusted_client_metadata_and_rejects_unlinked_receipts(self):
        self.issue()
        models.Client.objects.filter(pk=self.client.pk).update(name="<script>alert(1)</script>")
        url=f"/api/v1/receivables/statements/{self.invoice.pk}/"
        result=self.api.get(url)
        self.assertContains(result,"&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(result,"<script>")
        models.Payment.objects.create(organisation=self.org,branch=self.branch,invoice=self.invoice,
            reference="UNLINKED-SYNTHETIC",received_on=self.today,amount=Decimal("10.00"))
        models.Invoice.objects.filter(pk=self.invoice.pk).update(status="part_paid")
        self.assertEqual(self.api.get(url).status_code,409)


    def test_corrupt_credit_history_blocks_receipt_and_printable_statement(self):
        self.issue()
        root="/api/v1/receivables/credit-proposals/"
        self.api.force_authenticate(user=self.author)
        body={"invoice":self.invoice.pk,"subtotal":"100.00","tax":"15.00",
            "reason":"Synthetic reservation before receipt.","submission_id":str(uuid.uuid4())}
        result=self.api.post(root,body,format="json")
        self.assertEqual(result.status_code,201,result.data)
        pk=result.data["id"]
        self.api.force_authenticate(user=self.poster)
        self.assertEqual(self.api.post(f"{root}{pk}/decision/",{"action":"review",
            "note":"Independent synthetic credit review."},format="json").status_code,200)
        statement=f"/api/v1/receivables/statements/{self.invoice.pk}/"
        self.assertEqual(self.api.get(statement).status_code,200)
        models.CustomerCreditProposal.objects.filter(pk=pk).update(subtotal=Decimal("105"),tax=Decimal("10"))
        self.assertEqual(self.api.get(statement).status_code,409)
        self.assertEqual(self.propose("receipt","SYNTHETIC-CREDIT-CORRUPT",cash=self.bank.pk,amount="100.00",
            received_on=self.today.isoformat()).status_code,409)
        self.assertEqual(models.Payment.objects.count(),0)
        self.assertEqual(models.JournalEntry.objects.count(),1)

    def test_orphan_credit_audit_blocks_receipt_even_if_proposal_is_missing(self):
        self.issue()
        self.api.force_authenticate(user=self.author)
        result=self.api.post("/api/v1/receivables/credit-proposals/",{"invoice":self.invoice.pk,
            "subtotal":"100.00","tax":"0.00","reason":"Synthetic reservation before receipt.",
            "submission_id":str(uuid.uuid4())},format="json")
        self.assertEqual(result.status_code,201,result.data)
        models.CustomerCreditProposal.objects.filter(pk=result.data["id"]).delete()
        self.assertEqual(self.propose("receipt","SYNTHETIC-CREDIT-ORPHAN",cash=self.bank.pk,amount="100.00",
            received_on=self.today.isoformat()).status_code,409)
        self.assertEqual(self.api.get(f"/api/v1/receivables/statements/{self.invoice.pk}/").status_code,409)
        self.assertEqual(models.Payment.objects.count(),0)
