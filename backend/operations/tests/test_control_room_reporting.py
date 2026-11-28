from datetime import timedelta
import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import AccessGrant,AuditEvent,Branch,Client,Contract,ContractResponseTarget,ControlRoomCase,Incident,Organisation,Region,Site


class CommandReportingTests(TestCase):
    def setUp(self):
        self.org=Organisation.objects.create(name="Reporting training",slug="reporting-training")
        self.branch=Branch.objects.create(organisation=self.org,name="Main",code="MAIN")
        self.sibling=Branch.objects.create(organisation=self.org,name="Sibling",code="SIB")
        region=Region.objects.create(organisation=self.org,name="Training region",code="TR")
        client=Client.objects.create(organisation=self.org,branch=self.branch,name="Synthetic client")
        self.site=Site.objects.create(organisation=self.org,branch=self.branch,client=client,region=region,name="Test gate",code="GATE")
        self.manager=get_user_model().objects.create_user("report-manager")
        self.other=get_user_model().objects.create_user("report-other")
        AccessGrant.objects.create(user=self.manager,organisation=self.org,branch=self.branch,role="operations")
        AccessGrant.objects.create(user=self.other,organisation=self.org,branch=self.sibling,role="operations")
        self.api=APIClient();self.api.force_authenticate(user=self.manager)
        self.log="/api/v1/control-room/operator-log/"
        self.report="/api/v1/control-room/response-report/"

    def test_append_log_replay_and_scope(self):
        body={"organisation":self.org.pk,"branch":self.branch.pk,"kind":"handover",
            "note":"Synthetic shift coordination entry only.","event_id":str(uuid.uuid4())}
        first=self.api.post(self.log,body,format="json")
        self.assertEqual(first.status_code,201,first.data)
        replay=self.api.post(self.log,body,format="json")
        self.assertEqual(replay.status_code,200,replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(self.api.post(self.log,{**body,"note":"Changed synthetic log entry."},format="json").status_code,409)
        self.assertEqual(AuditEvent.objects.filter(resource="ControlRoomDailyLog").count(),1)
        self.assertEqual(self.api.get(self.log,{"organisation":self.org.pk}).data["total"],1)
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.post(self.log,body,format="json").status_code,404)
        self.assertEqual(self.api.get(self.log,{"organisation":self.org.pk}).data["total"],0)

    def test_report_median_and_missing_are_distinct(self):
        now=timezone.now()
        opened=now-timedelta(hours=3)
        for n,minutes in enumerate((5,15,None)):
            incident=Incident.objects.create(organisation=self.org,branch=self.branch,site=self.site,
                reference=f"REPORT-{n}",title="Synthetic incident",description="Training only.",occurred_at=opened,severity="high",status="open")
            ControlRoomCase.objects.create(incident=incident,opened_by=self.manager,opened_at=opened,
                acknowledged_at=opened+timedelta(minutes=minutes) if minutes is not None else None,
                ack_due_at=opened+timedelta(minutes=10))
        result=self.api.get(self.report,{"organisation":self.org.pk})
        self.assertEqual(result.status_code,200,result.data)
        metric=result.data["summary"]["acknowledgment"]
        self.assertEqual(metric["median_minutes"],10)
        self.assertEqual(metric["recorded"],2)
        self.assertEqual(metric["missing"],1)
        self.assertEqual(metric["on_time"],1)
        self.assertEqual(metric["late_or_overdue"],2)
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.get(self.report,{"organisation":self.org.pk}).data["summary"]["cases"],0)

    def test_contract_target_future_effective_scope_and_snapshot(self):
        from datetime import datetime,time
        from zoneinfo import ZoneInfo
        from operations.control_room_alert_service import set_deadlines
        today=timezone.localdate(timezone=ZoneInfo("Africa/Accra"))
        tomorrow=today+timedelta(days=1)
        contract=Contract.objects.create(organisation=self.org,branch=self.branch,client=self.site.client,
            contract_number="REPORT-CTR",title="Synthetic contract",starts_on=today,ends_on=today+timedelta(days=90),status="active")
        body={"contract":contract.pk,"severity":"high","effective_from":tomorrow.isoformat(),
            "effective_until":(tomorrow+timedelta(days=15)).isoformat(),"acknowledge_minutes":7,"response_minutes":23,
            "reason":"Synthetic contract response target authorized for training."}
        endpoint="/api/v1/control-room/contract-targets/"
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.post(endpoint,body,format="json").status_code,404)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.api.post(endpoint,{**body,"effective_from":today.isoformat()},format="json").status_code,400)
        saved=self.api.post(endpoint,body,format="json")
        self.assertEqual(saved.status_code,201,saved.data)
        self.assertEqual(self.api.post(endpoint,body,format="json").status_code,409)
        self.assertEqual(ContractResponseTarget.objects.count(),1)
        opened=datetime.combine(tomorrow,time(hour=9),ZoneInfo("Africa/Accra"))
        incident=Incident.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            reference="REPORT-POLICY",title="Synthetic incident",description="Training only.",
            occurred_at=opened,severity="high",status="open")
        case=ControlRoomCase.objects.create(incident=incident,opened_by=self.manager,opened_at=opened)
        set_deadlines(case)
        self.assertEqual(case.ack_due_at,opened+timedelta(minutes=7))
        self.assertEqual(case.response_due_at,opened+timedelta(minutes=23))
        contract.status="terminated";contract.save(update_fields=["status"])
        set_deadlines(case)
        self.assertEqual(case.response_due_at,opened+timedelta(minutes=23))
        self.assertEqual(AuditEvent.objects.filter(action="contract_response_target_snapshot").count(),1)
