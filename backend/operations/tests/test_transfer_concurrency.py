"""Actual PostgreSQL concurrent custody/handover versus branch transfer tests."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from django.contrib.auth import get_user_model
from django.db import connections,connection,transaction
from django.test import TransactionTestCase,skipUnlessDBFeature
from django.utils import timezone
from rest_framework.test import APIClient
from operations import models


@skipUnlessDBFeature("has_select_for_update")
class TransferConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.org=models.Organisation.objects.create(name="Synthetic mobility race",slug="mobility-race")
        self.source=models.Branch.objects.get(organisation=self.org,is_head_office=True)
        self.dest=models.Branch.objects.create(organisation=self.org,code="DEST",name="Destination")
        U=get_user_model()
        self.author=U.objects.create_user("mobility-race-author")
        self.hq=U.objects.create_user("mobility-race-hq")
        self.guard_user=U.objects.create_user("mobility-race-guard")
        self.receiver_user=U.objects.create_user("mobility-race-receiver")
        for user,branch,role in ((self.author,self.source,"operations"),(self.hq,None,"hr"),
                (self.guard_user,self.source,"guard"),(self.receiver_user,self.source,"guard")):
            models.AccessGrant.objects.create(organisation=self.org,user=user,branch=branch,role=role)
        self.guard=models.Employee.objects.create(organisation=self.org,branch=self.source,user=self.guard_user,
            employee_number="RACE-001",first_name="Synthetic",last_name="Guard",role="guard")
        self.receiver=models.Employee.objects.create(organisation=self.org,branch=self.source,user=self.receiver_user,
            employee_number="RACE-002",first_name="Synthetic",last_name="Receiver",role="guard")
        region=models.Region.objects.create(organisation=self.org,code="RACE",name="Synthetic region")
        client=models.Client.objects.create(organisation=self.org,branch=self.source,name="Synthetic client")
        self.site=models.Site.objects.create(organisation=self.org,branch=self.source,region=region,client=client,
            code="RACE",name="Synthetic post")
        api=APIClient();api.force_authenticate(self.author)
        result=api.post("/api/v1/staff-transfers/",{"employee":self.guard.pk,"to_branch":self.dest.pk,
            "reason":"Synthetic branch mobility race test."},format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.transfer_id=result.data["id"]

    def compete(self,other_user,other_url,payload):
        barrier=Barrier(2)
        def worker(user_id,url,body):
            try:
                user=get_user_model().objects.get(pk=user_id)
                api=APIClient();api.force_authenticate(user)
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("SET LOCAL lock_timeout = '10s'")
                    barrier.wait(timeout=10)
                    r=api.post(url,body,format="json")
                    return r.status_code
            finally:
                connections.close_all()
        transfer=(self.hq.pk,f"/api/v1/staff-transfers/{self.transfer_id}/decision/",
            {"decision":"approve","decision_note":"Synthetic independent mobility review."})
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(worker,*transfer)
            b=pool.submit(worker,other_user.pk,other_url,payload)
            statuses=(a.result(timeout=25),b.result(timeout=25))
        self.guard.refresh_from_db()
        self.assertIn(statuses,[(200,400),(200,404),(400,201)],statuses)
        self.assertEqual(self.guard.branch_id,self.dest.pk if statuses[0]==200 else self.source.pk)
        return statuses

    def test_equipment_registration_cannot_create_old_branch_custody_after_transfer(self):
        result=self.compete(self.author,"/api/v1/equipment/register/",{"site":self.site.pk,"custodian":self.guard.pk,
            "tag":"RACE-RADIO","name":"Synthetic radio","condition":"good","note":"Synthetic concurrent custody test."})
        items=models.SiteEquipment.objects.filter(custodian=self.guard)
        self.assertEqual(items.count(),int(result[1]==201))
        self.assertFalse(items.exclude(branch_id=self.guard.branch_id).exists())

    def test_ended_duty_handover_cannot_open_after_transfer(self):
        now=timezone.now()
        outgoing=models.Shift.objects.create(organisation=self.org,branch=self.source,site=self.site,
            starts_at=now-timedelta(hours=17),ends_at=now-timedelta(hours=9))
        incoming=models.Shift.objects.create(organisation=self.org,branch=self.source,site=self.site,
            starts_at=now-timedelta(hours=9),ends_at=now-timedelta(hours=1))
        old=models.ShiftAssignment.objects.create(shift=outgoing,employee=self.guard)
        new=models.ShiftAssignment.objects.create(shift=incoming,employee=self.receiver)
        result=self.compete(self.guard_user,"/api/v1/shift-handovers/",{"outgoing_assignment_id":old.pk,
            "incoming_assignment_id":new.pk,"outgoing_summary":"Synthetic concurrent historical handover."})
        self.assertEqual(models.ShiftHandover.objects.count(),int(result[1]==201))
        self.assertFalse(models.ShiftHandover.objects.exclude(branch_id=self.guard.branch_id).exists())
