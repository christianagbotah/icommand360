from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase,override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import (Organisation,Branch,Region,Client,Site,Contract,Incident,
    AccessGrant,ClientServiceRelease,AuditEvent,Employee,Shift,ShiftAssignment,ShiftHandover)
from operations.control_room_reporting_views import GHANA


class ClientServiceReleaseTests(TestCase):
    def setUp(self):
        self.today=timezone.localdate(timezone=GHANA)
        self.org=Organisation.objects.create(name="Synthetic client release",slug="synthetic-client-release")
        self.branch=Branch.objects.create(organisation=self.org,code="ACC",name="Accra")
        self.region=Region.objects.create(organisation=self.org,code="GA",name="Greater Accra")
        self.customer=Client.objects.create(organisation=self.org,branch=self.branch,name="Synthetic client",status="active")
        self.site=Site.objects.create(organisation=self.org,branch=self.branch,region=self.region,client=self.customer,code="ONE",name="Synthetic site")
        self.other_site=Site.objects.create(organisation=self.org,branch=self.branch,region=self.region,client=self.customer,code="TWO",name="Sibling site")
        self.contract=Contract.objects.create(organisation=self.org,branch=self.branch,client=self.customer,
            contract_number="SYN-001",title="Synthetic contract",signed_on=self.today-timedelta(days=10),
            starts_on=self.today-timedelta(days=9),ends_on=self.today+timedelta(days=60),status="active")
        self.incident=Incident.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            reference="PRIVATE-001",title="Private synthetic title",description="Private synthetic narrative",
            occurred_at=timezone.now()-timedelta(days=1),status="resolved",severity="high")
        User=get_user_model()
        self.operator=User.objects.create_user("synthetic-release-operator")
        self.hq=User.objects.create_user("synthetic-release-hq")
        self.client_user=User.objects.create_user("synthetic-release-client")
        self.sibling_user=User.objects.create_user("synthetic-release-sibling")
        self.general=User.objects.create_user("synthetic-release-general")
        AccessGrant.objects.create(user=self.operator,organisation=self.org,branch=self.branch,role="operations")
        AccessGrant.objects.create(user=self.hq,organisation=self.org,role="executive")
        AccessGrant.objects.create(user=self.client_user,organisation=self.org,role="client",client=self.customer,site=self.site)
        AccessGrant.objects.create(user=self.sibling_user,organisation=self.org,role="client",client=self.customer,site=self.other_site)
        AccessGrant.objects.create(user=self.general,organisation=self.org,role="client",client=self.customer)
        self.api=APIClient();self.api.force_authenticate(user=self.operator)
        self.root="/api/v1/client-service/releases/"
        self.portal="/api/v1/client-service/portal/"
        self.body={"site":self.site.pk,"contract":self.contract.pk,"kind":"incident","source":self.incident.pk,
            "approval_reference":"SYNTHETIC-CONSENT-001","expires_on":(self.today+timedelta(days=5)).isoformat()}
        self.decision={"action":"approve","note":"Synthetic independent consent review."}

    def propose(self):
        return self.api.post(self.root,self.body,format="json")

    def approve(self):
        r=self.propose();self.assertEqual(r.status_code,201,r.data)
        pk=r.data["id"]
        self.assertEqual(self.api.post(f"{self.root}{pk}/decision/",self.decision,format="json").status_code,403)
        self.api.force_authenticate(user=self.hq)
        result=self.api.post(f"{self.root}{pk}/decision/",self.decision,format="json")
        self.assertEqual(result.status_code,200,result.data)
        return pk

    @override_settings(IC_CLIENT_SERVICE_RELEASE_ENABLED=False)
    def test_default_disabled(self):
        self.assertEqual(self.propose().status_code,403)
        self.api.force_authenticate(user=self.client_user)
        self.assertFalse(self.api.get(self.portal).data["enabled"])

    @override_settings(IC_CLIENT_SERVICE_RELEASE_ENABLED=True)
    def test_minimal_allowlist_independent_approval_scope_and_revoke(self):
        pk=self.approve()
        for denied in (self.operator,self.sibling_user,self.general,self.hq):
            self.api.force_authenticate(user=denied)
            self.assertEqual(self.api.get(self.portal).data["results"],[])
        self.api.force_authenticate(user=self.client_user)
        response=self.api.get(self.portal)
        self.assertEqual(response.status_code,200,response.data)
        self.assertIn("no-store",response["Cache-Control"])
        self.assertEqual(response.data["results"],[{"site":self.site.name,"day":timezone.localtime(self.incident.occurred_at,GHANA).date().isoformat(),
            "category":"incident_status","status":"internally_resolved_incident"}])
        self.assertNotIn("PRIVATE-001",str(response.data));self.assertNotIn(self.incident.description,str(response.data))
        self.assertEqual(self.api.post(f"{self.root}{pk}/decision/",self.decision,format="json").status_code,404)
        self.api.force_authenticate(user=self.operator)
        revoked=self.api.post(f"{self.root}{pk}/decision/",{"action":"revoke","note":"Synthetic consent withdrawal confirmed."},format="json")
        self.assertEqual(revoked.status_code,200,revoked.data)
        self.api.force_authenticate(user=self.client_user)
        self.assertEqual(self.api.get(self.portal).data["results"],[])

    @override_settings(IC_CLIENT_SERVICE_RELEASE_ENABLED=True)
    def test_source_change_contract_expiry_and_grant_removal_hide_release(self):
        pk=self.approve()
        self.api.force_authenticate(user=self.client_user)
        self.assertEqual(len(self.api.get(self.portal).data["results"]),1)
        self.incident.status="open";self.incident.save(update_fields=["status","updated_at"])
        self.assertEqual(self.api.get(self.portal).data["results"],[])
        # Restore the synthetic source revision solely to exercise other gates.
        row=ClientServiceRelease.objects.get(pk=pk)
        Incident.objects.filter(pk=self.incident.pk).update(status="resolved",updated_at=row.source_revision)
        self.contract.status="terminated";self.contract.save(update_fields=["status"])
        self.assertEqual(self.api.get(self.portal).data["results"],[])
        self.contract.status="active";self.contract.save(update_fields=["status"])
        AccessGrant.objects.filter(user=self.client_user).delete()
        self.assertEqual(self.api.get(self.portal).data["results"],[])

    @override_settings(IC_CLIENT_SERVICE_RELEASE_ENABLED=True)
    def test_ended_approved_handover_only_minimal_continuity(self):
        now=timezone.now()
        User=get_user_model()
        outgoing_user=User.objects.create_user("synthetic-outgoing")
        incoming_user=User.objects.create_user("synthetic-incoming")
        supervisor=User.objects.create_user("synthetic-independent-supervisor")
        officers=[Employee.objects.create(organisation=self.org,branch=self.branch,user=u,
            employee_number=f"SYN-{i}",first_name="Private",last_name=f"Officer{i}")
            for i,u in enumerate((outgoing_user,incoming_user))]
        shifts=[Shift.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            starts_at=now-timedelta(hours=h),ends_at=now-timedelta(hours=h-8)) for h in (20,12)]
        assignments=[ShiftAssignment.objects.create(shift=s,employee=e) for s,e in zip(shifts,officers)]
        handover=ShiftHandover.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            outgoing=assignments[0],incoming=assignments[1],initiated_by=outgoing_user,
            receiver=incoming_user,reviewed_by=supervisor,outgoing_summary="Private synthetic narrative",
            received_at=now-timedelta(hours=11),reviewed_at=now-timedelta(hours=10),status="pending_supervisor")
        self.body.update(kind="handover",source=handover.pk)
        self.assertEqual(self.propose().status_code,409)
        handover.status="approved";handover.save(update_fields=["status","updated_at"])
        self.approve()
        self.api.force_authenticate(user=self.client_user)
        self.assertEqual(self.api.get(self.portal).data["results"],[{
            "site":self.site.name,"day":timezone.localtime(handover.reviewed_at,GHANA).date().isoformat(),
            "category":"handover_continuity","status":"internally_reviewed_handover"}])
        self.assertNotIn("Private synthetic narrative",str(self.api.get(self.portal).data))
        handover.status="rejected";handover.save(update_fields=["status","updated_at"])
        self.assertEqual(self.api.get(self.portal).data["results"],[])
