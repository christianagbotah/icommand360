"""Source-linked bank-fee expense journal, bank evidence and reviewer boundaries."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from operations import models
from . import test_bank_reconciliation as fixture


class SupplierBankFeeTests(TestCase):
    setUpTestData = fixture.SupplierBankReconciliationTests.__dict__["setUpTestData"]

    def setUp(self):
        cache.clear()
        fixture.SupplierBankReconciliationTests.setUp(self)

    use = fixture.SupplierBankReconciliationTests.use
    new_supplier = fixture.SupplierBankReconciliationTests.new_supplier
    supplier = fixture.SupplierBankReconciliationTests.supplier
    po = fixture.SupplierBankReconciliationTests.po
    po_approved = fixture.SupplierBankReconciliationTests.po_approved
    receipt = fixture.SupplierBankReconciliationTests.receipt
    verify = fixture.SupplierBankReconciliationTests.verify
    invoice = fixture.SupplierBankReconciliationTests.invoice
    approve_invoice = fixture.SupplierBankReconciliationTests.approve_invoice
    setup_payable = fixture.SupplierBankReconciliationTests.setup_payable
    payment_plan = fixture.SupplierBankReconciliationTests.payment_plan
    approve_plan = fixture.SupplierBankReconciliationTests.approve_plan
    import_csv = fixture.SupplierBankReconciliationTests.import_csv
    statement_entry = fixture.SupplierBankReconciliationTests.statement_entry
    match = fixture.SupplierBankReconciliationTests.match
    confirm = fixture.SupplierBankReconciliationTests.confirm
    setup_match = fixture.SupplierBankReconciliationTests.setup_match
    aging = fixture.SupplierBankReconciliationTests.aging

    def original(self):
        plan, invoice, line, entry, settlement = self.setup_match()
        response = self.confirm(settlement)
        self.assertEqual(response.status_code, 200, response.data)
        return plan, invoice, entry, settlement, response.data["journal"]

    def fee_debit(self, amount="2.75", reference="BANK-FEE-001",
                  memo="Bank transfer fee charged for BANK-TXN-001", bank=None,
                  branch=None, direction="debit", user=None, posted_on=None):
        response = self.import_csv(
            amount=amount, transaction_ref=reference, direction=direction,
            memo=memo, bank=bank, branch=branch, user=user, posted_on=posted_on,
            source="Bank statement source fee record and outgoing transfer reference",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return self.statement_entry()

    def submit_fee(self, reconciliation, debit, account=None, user=None, reason=None):
        self.use(user or self.clerk)
        return self.api.post("/api/v1/supplier-bank-fees/", {
            "reconciliation": reconciliation, "bank_entry": debit,
            "expense_account": (account or self.expense).pk,
            "reason": reason or "Bank transfer administration fee recorded in official statement",
        }, format="json")

    def decide_fee(self, pk, decision="confirm", user=None, when=None):
        self.use(user or self.hq)
        payload = {
            "decision": decision,
            "reason": "Bank statement entry independently checked against source payment, charge description and expense account",
        }
        if decision == "confirm":
            payload["posting_date"] = (when or self.today).isoformat()
        return self.api.post(f"/api/v1/supplier-bank-fees/{pk}/decision/", payload, format="json")

    def ready(self):
        plan, invoice, original_debit, reconciliation, original_journal = self.original()
        fee = self.fee_debit()
        submitted = self.submit_fee(reconciliation, fee)
        self.assertEqual(submitted.status_code, 201, submitted.data)
        return plan, invoice, original_debit, reconciliation, original_journal, fee, submitted.data["id"]

    def test_expense_and_bank_are_balanced_and_supplier_ap_is_untouched(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")
        self.assertEqual(models.JournalEntry.objects.count(), 2)
        result = self.decide_fee(fee_id)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["status"], "confirmed")
        self.assertEqual(result.data["supplier_ap_affected"], False)
        self.assertEqual(result.data["evidence_basis"], "ENCRYPTED_MANUAL_BANK_DEBIT_NOT_BANK_API_AUTHENTICATED")
        self.assertEqual(result.data["original_journal"], original_journal)
        posted = models.JournalEntry.objects.get(pk=result.data["journal"])
        self.assertEqual(posted.status, "posted")
        self.assertIsNone(posted.reversal_of_id)
        self.assertEqual(posted.branch_id, self.accra.pk)
        self.assertEqual([
            (line.account_id, line.debit, line.credit)
            for line in posted.lines.order_by("line_number")
        ], [
            (self.expense.pk, Decimal("2.75"), Decimal("0.00")),
            (self.bank.pk, Decimal("0.00"), Decimal("2.75")),
        ])
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status, "settled")
        self.assertEqual(models.JournalEntry.objects.get(pk=original_journal).status, "posted")
        self.assertEqual(models.JournalEntry.objects.count(), 3)
        self.use(self.hq)
        trial = self.api.get(f"/api/v1/ledger-trial-balance/?organisation={self.org.pk}")
        self.assertEqual(trial.status_code, 200, trial.data)
        self.assertTrue(any(x["account"] == self.expense.pk for x in trial.data["accounts"]))

    def test_request_only_does_not_post_bank_fee(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        self.assertEqual(models.SupplierBankFee.objects.get(pk=fee_id).status, "pending")
        self.assertEqual(models.JournalEntry.objects.count(), 2)
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")

    def test_confirm_retry_does_not_post_second_journal(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        first = self.decide_fee(fee_id)
        self.assertEqual(first.status_code, 200, first.data)
        second = self.decide_fee(fee_id)
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(first.data["journal"], second.data["journal"])
        self.assertEqual(models.JournalEntry.objects.count(), 3)
        self.assertEqual(self.submit_fee(rec, bank_fee).status_code, 400)

    def test_separate_bank_charge_debit_required_and_fee_description_validated(self):
        plan, invoice, original_debit, rec, original_journal = self.original()
        bad = [
            self.fee_debit(reference="FEE-INCOME-001", direction="credit"),
            self.fee_debit(reference="FEE-NONBANK-002", memo="Other BANK-TXN-001 transfer expense"),
            self.fee_debit(reference="FEE-UNKNOWN-003", memo="Bank charge for another transaction"),
            self.fee_debit(reference="FEE-OVERLIMIT-004", amount="51.00"),
        ]
        for entry in bad:
            denied = self.submit_fee(rec, entry)
            self.assertEqual(denied.status_code, 400, denied.data)
        self.assertEqual(self.submit_fee(rec, original_debit).status_code, 400)
        self.assertEqual(models.SupplierBankFee.objects.count(), 0)
        self.assertEqual(models.JournalEntry.objects.count(), 2)

    def test_bank_fee_requires_same_asset_bank_account_and_branch(self):
        plan, invoice, original_debit, rec, original_journal = self.original()
        secondary = models.LedgerAccount.objects.create(
            organisation=self.org, code="1011", name="Bank secondary account", type="asset"
        )
        different = self.fee_debit(reference="FEE-WRONG-ACCOUNT-001", bank=secondary)
        self.assertEqual(self.submit_fee(rec, different).status_code, 400)

    def test_fee_expense_must_be_active_company_owned_and_expense_type(self):
        plan, invoice, original_debit, rec, original_journal = self.original()
        bank_fee = self.fee_debit()
        for account in (self.ap, self.bank, self.foreign_expense):
            denied = self.submit_fee(rec, bank_fee, account=account)
            self.assertEqual(denied.status_code, 400, denied.data)
        disabled = models.LedgerAccount.objects.create(
            organisation=self.org, code="5199", name="Disabled bank fee expenses",
            type="expense", posting_allowed=False
        )
        self.assertEqual(self.submit_fee(rec, bank_fee, account=disabled).status_code, 400)
        self.assertEqual(models.SupplierBankFee.objects.count(), 0)

    def test_fee_bank_debit_cannot_be_claimed_twice_while_pending_or_confirmed(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        self.assertEqual(self.submit_fee(rec, bank_fee).status_code, 400)
        self.assertEqual(self.decide_fee(fee_id).status_code, 200)
        self.assertEqual(self.submit_fee(rec, bank_fee).status_code, 400)
        self.use(self.clerk)
        result = self.api.get(f"/api/v1/bank-statement-entries/?organisation={self.org.pk}")
        self.assertEqual(result.status_code, 200, result.data)
        fee = next(e for e in result.data if e["id"] == bank_fee)
        self.assertTrue(fee["matched"])
        self.assertTrue(fee["matched_fee"])
        self.assertEqual(fee["matched_plan"], plan)

    def test_rejected_charge_does_not_post_and_releases_new_review(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        result = self.decide_fee(fee_id, decision="reject")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["status"], "rejected")
        self.assertEqual(models.JournalEntry.objects.count(), 2)
        again = self.submit_fee(rec, bank_fee)
        self.assertEqual(again.status_code, 201, again.data)
        self.assertEqual(self.decide_fee(again.data["id"]).status_code, 200)
        self.assertEqual(models.JournalEntry.objects.count(), 3)
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")

    def test_segregation_of_duties_applies_to_all_bank_fee_reviews(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        self.assertEqual(self.decide_fee(fee_id, user=self.clerk).status_code, 403)
        self.assertEqual(self.decide_fee(fee_id, user=self.hq2).status_code, 403)
        self.assertEqual(self.decide_fee(fee_id, user=self.hq).status_code, 200)

    def test_officer_who_imported_fee_statement_cannot_approve_own_evidence(self):
        plan, invoice, original_debit, rec, original_journal = self.original()
        bank_fee = self.fee_debit(user=self.hq)
        proposed = self.submit_fee(rec, bank_fee)
        self.assertEqual(proposed.status_code, 201, proposed.data)
        self.assertEqual(self.decide_fee(proposed.data["id"], user=self.hq).status_code, 403)
        self.assertEqual(models.JournalEntry.objects.count(), 2)

    def test_locked_period_and_future_date_block_cash_expense_posting(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        denied = self.decide_fee(fee_id, when=self.today + timedelta(days=1))
        self.assertEqual(denied.status_code, 400, denied.data)
        models.AccountingPeriod.objects.filter(pk=self.period.pk).update(
            locked_at=timezone.now(), locked_by=self.hq
        )
        denied = self.decide_fee(fee_id)
        self.assertEqual(denied.status_code, 400, denied.data)
        self.assertEqual(models.JournalEntry.objects.count(), 2)
        self.assertEqual(models.SupplierBankFee.objects.get(pk=fee_id).status, "pending")

    def test_source_csv_tampering_blocks_fee_request_and_approval(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        statement = models.BankStatementEntry.objects.get(pk=bank_fee).statement
        models.BankStatementImport.objects.filter(pk=statement.pk).update(raw_csv=b"corrupt and non-GCM statement")
        refused = self.decide_fee(fee_id)
        self.assertEqual(refused.status_code, 400, refused.data)
        self.assertEqual(models.SupplierBankFee.objects.get(pk=fee_id).status, "pending")
        self.assertEqual(models.JournalEntry.objects.count(), 2)

    def test_fee_import_is_independent_of_supplier_return_and_ap(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        self.assertEqual(self.decide_fee(fee_id).status_code, 200)
        refund = self.import_csv(amount="20.00", transaction_ref="BANK-RETURN-INDEP-001",
                                 direction="credit", memo="Bank return BANK-TXN-001")
        self.assertEqual(refund.status_code, 201, refund.data)
        entry = self.statement_entry()
        self.use(self.clerk)
        requested = self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": rec, "bank_entry": entry,
            "reason": "Bank returned a portion of original supplier transfer after charging a fee",
        }, format="json")
        self.assertEqual(requested.status_code, 201, requested.data)
        self.use(self.hq)
        confirmed = self.api.post(
            f"/api/v1/supplier-bank-reversals/{requested.data['id']}/decision/",
            {"decision": "confirm", "posting_date": self.today.isoformat(),
             "reason": "Separate bank return independently verified"},
            format="json"
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.data)
        self.assertEqual(self.aging()["totals"]["outstanding"], "95.00")
        self.assertEqual(models.SupplierBankFee.objects.get(pk=fee_id).status, "confirmed")

    def test_generic_ledger_reversal_cannot_destroy_source_bank_fee_journal(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        posted = self.decide_fee(fee_id)
        self.assertEqual(posted.status_code, 200, posted.data)
        self.use(self.hq2)
        denied = self.api.post(f"/api/v1/ledger-journals/{posted.data['journal']}/reverse/", {
            "reason": "Unrelated manual reversal bypass of source bank fee audit",
            "entry_date": self.today.isoformat()
        }, format="json")
        self.assertEqual(denied.status_code, 400, denied.data)
        self.assertEqual(self.aging()["totals"]["outstanding"], "75.00")
        self.assertEqual(models.JournalEntry.objects.count(), 3)

    def test_foreign_tenant_and_non_finance_roles_cannot_access_fee_records(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        for user in (self.foreign, self.buyer):
            self.use(user)
            self.assertEqual(self.api.get(
                f"/api/v1/supplier-bank-fees/?organisation={self.org.pk}"
            ).status_code, 403)
            self.assertEqual(self.submit_fee(rec, bank_fee, user=user).status_code, 403)
            self.assertEqual(self.decide_fee(fee_id, user=user).status_code, 403)

    def test_ambiguous_fee_entry_is_explicitly_rejected(self):
        plan, invoice, original_debit, rec, original_journal = self.original()
        bank_fee = self.fee_debit(memo="BANK-TXN-001 unrelated transfer", reference="BANK-AMBIG-FEE-001")
        self.assertEqual(self.submit_fee(rec, bank_fee).status_code, 400)
        self.assertEqual(models.SupplierBankFee.objects.count(), 0)

    def test_confirmed_bank_fee_retry_succeeds_after_accounting_period_is_locked(self):
        plan, invoice, original_debit, rec, original_journal, bank_fee, fee_id = self.ready()
        first = self.decide_fee(fee_id)
        self.assertEqual(first.status_code, 200, first.data)
        models.AccountingPeriod.objects.filter(pk=self.period.pk).update(
            locked_at=timezone.now(), locked_by=self.hq
        )
        repeated = self.decide_fee(fee_id)
        self.assertEqual(repeated.status_code, 200, repeated.data)
        self.assertEqual(repeated.data["journal"], first.data["journal"])
        self.assertEqual(models.JournalEntry.objects.count(), 3)

    def test_bank_reference_must_not_be_a_prefix_of_another_transaction(self):
        plan, invoice, original_debit, rec, original_journal = self.original()
        bank_fee = self.fee_debit(
            memo="Bank transfer fee for BANK-TXN-001-FAKE", reference="BANK-FEE-PREFIX-001"
        )
        result = self.submit_fee(rec, bank_fee)
        self.assertEqual(result.status_code, 400, result.data)
        self.assertEqual(models.SupplierBankFee.objects.count(), 0)

    def test_dedicated_bank_fee_starter_account_can_be_seeded_without_overwriting_custom_accounts(self):
        self.use(self.hq)
        result = self.api.post("/api/v1/ledger-accounts/starter/", {
            "organisation": self.org.pk
        }, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        bank_fee = models.LedgerAccount.objects.get(organisation=self.org, code="5700")
        self.assertEqual(bank_fee.type, "expense")
        self.assertEqual(bank_fee.name, "Bank charges and transfer fees")
        self.assertTrue(bank_fee.posting_allowed)
        self.assertEqual(self.api.post("/api/v1/ledger-accounts/starter/", {
            "organisation": self.org.pk
        }, format="json").status_code, 200)
        self.assertEqual(models.LedgerAccount.objects.filter(
            organisation=self.org, code="5700"
        ).count(), 1)

    def test_fee_from_original_transfer_may_post_after_confirmed_full_bank_return(self):
        plan, invoice, original_debit, rec, original_journal = self.original()
        refund = self.import_csv(
            amount="50.00", direction="credit", transaction_ref="BANK-FULLRETURN-001",
            memo="Bank return of BANK-TXN-001"
        )
        self.assertEqual(refund.status_code, 201, refund.data)
        incoming = self.statement_entry()
        self.use(self.clerk)
        returned = self.api.post("/api/v1/supplier-bank-reversals/", {
            "reconciliation": rec,
            "bank_entry": incoming,
            "reason": "Original supplier transfer was returned in full by bank",
        }, format="json")
        self.assertEqual(returned.status_code, 201, returned.data)
        self.use(self.hq)
        done = self.api.post(
            f"/api/v1/supplier-bank-reversals/{returned.data['id']}/decision/",
            {"decision": "confirm", "posting_date": self.today.isoformat(),
             "reason": "Bank credit independently checked for original full transfer"},
            format="json"
        )
        self.assertEqual(done.status_code, 200, done.data)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status, "reversed")
        charge = self.fee_debit(
            amount="1.25", reference="BANK-FEE-AFTER-RETURN-001",
            memo="Bank fee for BANK-TXN-001 after failed transfer"
        )
        requested = self.submit_fee(rec, charge)
        self.assertEqual(requested.status_code, 201, requested.data)
        posted = self.decide_fee(requested.data["id"])
        self.assertEqual(posted.status_code, 200, posted.data)
        self.assertEqual(models.SupplierPaymentPlan.objects.get(pk=plan).status, "reversed")
        self.assertEqual(self.aging()["totals"]["outstanding"], "125.00")
