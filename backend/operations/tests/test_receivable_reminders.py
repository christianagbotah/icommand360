from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import AccessGrant,AuditEvent,Branch,Client,Invoice,Organisation,Payment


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
