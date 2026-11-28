"""Real PostgreSQL row-lock regression; never execute against production."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from django.contrib.auth import get_user_model
from django.db import connection,connections
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import AccessGrant,Branch,Client,ControlRoomCase,Employee,Incident,Organisation,Region,Site


@skipUnless(connection.vendor=="postgresql","Requires PostgreSQL row locking.")
class ResponderCapacityConcurrencyTests(TransactionTestCase):
    def test_two_initial_assignments_cannot_reserve_one_responder(self):
        org=Organisation.objects.create(name="Synthetic capacity race",slug="synthetic-capacity-race")
        branch=Branch.objects.create(organisation=org,code="TEST",name="Synthetic branch")
        region=Region.objects.create(organisation=org,code="TEST",name="Synthetic region")
        customer=Client.objects.create(organisation=org,branch=branch,name="Synthetic client")
        site=Site.objects.create(organisation=org,branch=branch,region=region,client=customer,code="TEST",name="Synthetic post")
        User=get_user_model()
        managers=[User.objects.create_user("synthetic-capacity-manager-"+str(i)) for i in range(2)]
        for manager in managers:AccessGrant.objects.create(user=manager,organisation=org,branch=branch,role="operations")
        responder_user=User.objects.create_user("synthetic-capacity-responder")
        AccessGrant.objects.create(user=responder_user,organisation=org,branch=branch,role="supervisor")
        responder=Employee.objects.create(organisation=org,branch=branch,user=responder_user,
            employee_number="RACE-1",first_name="Synthetic",last_name="Responder",role="supervisor")
        ids=[]
        for i,manager in enumerate(managers):
            incident=Incident.objects.create(organisation=org,branch=branch,site=site,reference="RACE-"+str(i),
                title="Synthetic capacity race",description="Synthetic only",occurred_at=timezone.now(),severity="high",status="open")
            ids.append(ControlRoomCase.objects.create(incident=incident,opened_by=manager,
                state="acknowledged",acknowledged_by=manager,acknowledged_at=timezone.now()).pk)
        barrier=Barrier(2)
        def assign(i):
            try:
                manager=User.objects.get(pk=managers[i].pk)
                api=APIClient();api.force_authenticate(user=manager)
                barrier.wait(timeout=10)
                response=api.post(f"/api/v1/control-room/cases/{ids[i]}/action/",
                    {"action":"assign","assigned_to":responder.pk,"note":"Synthetic concurrent assignment check."},format="json")
                return response.status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(assign,(0,1)))
        self.assertEqual(sorted(outcomes),[200,409])
        self.assertEqual(ControlRoomCase.objects.filter(pk__in=ids,assigned_to=responder,state="assigned").count(),1)
        self.assertEqual(ControlRoomCase.objects.filter(pk__in=ids,assigned_to__isnull=True,state="acknowledged").count(),1)
