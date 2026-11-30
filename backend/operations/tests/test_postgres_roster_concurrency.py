"""Run only on PostgreSQL; real overlapping transaction race with synthetic staff."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless
from django.contrib.auth import get_user_model
from django.db import close_old_connections,connection,connections
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import AccessGrant,Branch,Client,Employee,Organisation,Region,Shift,ShiftAssignment,Site


@skipUnless(connection.vendor=="postgresql","Requires production-style PostgreSQL locks.")
class ConcurrentRosterTests(TransactionTestCase):
    def test_two_overlapping_assignments_cannot_both_commit(self):
        org=Organisation.objects.create(name="Race training",slug="race-training")
        branch=Branch.objects.create(organisation=org,name="Main",code="MAIN")
        region=Region.objects.create(organisation=org,name="Region",code="R")
        client=Client.objects.create(organisation=org,branch=branch,name="Synthetic client")
        sites=[Site.objects.create(organisation=org,branch=branch,client=client,region=region,name=f"Gate {n}",code=f"G{n}") for n in range(2)]
        manager=get_user_model().objects.create_user("race-manager")
        AccessGrant.objects.create(user=manager,organisation=org,branch=branch,role="operations")
        officer=Employee.objects.create(organisation=org,branch=branch,employee_number="R01",first_name="Test",last_name="Officer")
        now=timezone.now()+timedelta(hours=2)
        shifts=[Shift.objects.create(organisation=org,branch=branch,site=site,starts_at=now,ends_at=now+timedelta(hours=6)) for site in sites]
        ready=Barrier(2)
        def assign(shift_id):
            close_old_connections()
            try:
                api=APIClient();api.force_authenticate(user=get_user_model().objects.get(pk=manager.pk))
                ready.wait(timeout=10)
                result=api.post("/api/v1/shift-assignments/",{"shift":shift_id,"employee":officer.pk},format="json")
                return result.status_code
            finally:
                # Explicit close: a healthy persistent connection can survive
                # close_old_connections() and prevent PostgreSQL test teardown.
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(assign,s.pk) for s in shifts]
            results=[f.result(timeout=30) for f in futures]
        self.assertEqual(sorted(results),[201,400])
        self.assertEqual(ShiftAssignment.objects.filter(employee=officer).count(),1)
