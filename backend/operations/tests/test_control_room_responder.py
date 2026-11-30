from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.control_room_assignment_service import scan_unanswered_assignments
from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, ControlRoomAssignmentEscalation,
    ControlRoomCase, ControlRoomEvent, ControlRoomInboxMessage,
    Employee, Incident, Organisation, Region, Site,
)


class ResponderAssignmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User=get_user_model()
        cls.org=Organisation.objects.create(name="Response Company",slug="response-company")
        cls.branch=Branch.objects.create(organisation=cls.org,name="Accra",code="ACC")
        cls.other_branch=Branch.objects.create(organisation=cls.org,name="Takoradi",code="TAK")
        cls.region=Region.objects.create(organisation=cls.org,name="Greater Accra",code="GAR")
        cls.client=Client.objects.create(organisation=cls.org,branch=cls.branch,name="Private Site")
        cls.site=Site.objects.create(
            organisation=cls.org,branch=cls.branch,client=cls.client,
            region=cls.region,code="SITE1",name="Facility Gate",
        )
        cls.manager=User.objects.create_user("assignment-manager",password="testing-only")
        cls.officer=User.objects.create_user("assignment-officer",password="testing-only")
        cls.replacement=User.objects.create_user("assignment-replacement",password="testing-only")
        cls.other_officer=User.objects.create_user("assignment-other",password="testing-only")
        cls.head=User.objects.create_user("assignment-hq",password="testing-only")
        AccessGrant.objects.create(user=cls.manager,organisation=cls.org,branch=cls.branch,role="operations")
        AccessGrant.objects.create(user=cls.officer,organisation=cls.org,branch=cls.branch,role="supervisor")
        AccessGrant.objects.create(user=cls.replacement,organisation=cls.org,branch=cls.branch,role="supervisor")
        AccessGrant.objects.create(user=cls.other_officer,organisation=cls.org,branch=cls.other_branch,role="supervisor")
        AccessGrant.objects.create(user=cls.head,organisation=cls.org,role="executive")
        cls.first_emp=Employee.objects.create(
            organisation=cls.org,branch=cls.branch,user=cls.officer,
            employee_number="R-01",first_name="Adjoa",last_name="Officer",role="supervisor",
        )
        cls.second_emp=Employee.objects.create(
            organisation=cls.org,branch=cls.branch,user=cls.replacement,
            employee_number="R-02",first_name="Kweku",last_name="Replacement",role="supervisor",
        )
        cls.outside_emp=Employee.objects.create(
            organisation=cls.org,branch=cls.other_branch,user=cls.other_officer,
            employee_number="R-03",first_name="Foreign",last_name="Officer",role="supervisor",
        )
        cls.incident=Incident.objects.create(
            organisation=cls.org,branch=cls.branch,site=cls.site,
            reference="ASSIGN-001",title="Fictional control-room test",
            description="Training-only scenario",severity=Incident.Severity.HIGH,
            status=Incident.Status.OPEN,occurred_at=timezone.now(),
        )

    def setUp(self):
        self.api=APIClient()
        self.api.force_authenticate(user=self.manager)

    def initialize(self):
        res=self.api.post("/api/v1/control-room/cases/",{
            "incident":self.incident.pk,
            "note":"This scenario needs documented internal coordination.",
        },format="json")
        self.assertEqual(res.status_code,201,res.data)
        pk=res.data["case"]["id"]
        res=self.api.post(f"/api/v1/control-room/cases/{pk}/action/",{
            "action":"acknowledge","note":"Manager acknowledged the incoming report.",
        },format="json")
        self.assertEqual(res.status_code,200,res.data)
        return pk

    def manager_action(self,pk,action,employee):
        return self.api.post(f"/api/v1/control-room/cases/{pk}/action/",{
            "action":action,"assigned_to":employee.pk,
            "note":"Supervisor reassignment documented for this facility.",
        },format="json")

    def answer(self,pk,generation,action,user=None):
        self.api.force_authenticate(user=user or self.officer)
        return self.api.post(f"/api/v1/control-room/my-assignments/{pk}/decision/",{
            "action":action,"generation":generation,
            "note":"Digital response assignment decision recorded by the officer.",
        },format="json")

    def test_assignment_is_pending_and_acceptance_required_before_start(self):
        pk=self.initialize()
        initial=self.manager_action(pk,"assign",self.first_emp)
        self.assertEqual(initial.status_code,200,initial.data)
        self.assertEqual(initial.data["case"]["assignment_status"],"pending")
        self.assertEqual(initial.data["case"]["assignment_generation"],1)
        self.assertIsNotNone(initial.data["case"]["assignment_due_at"])
        self.assertEqual(ControlRoomInboxMessage.objects.filter(recipient=self.officer).count(),1)
        denied=self.api.post(f"/api/v1/control-room/cases/{pk}/action/",{
            "action":"start_response",
            "note":"Manager must await confirmed responder acceptance.",
        },format="json")
        self.assertEqual(denied.status_code,409)
        tasks=self.api.get("/api/v1/control-room/my-assignments/").data["results"]
        self.assertEqual(tasks,[])
        self.api.force_authenticate(user=self.officer)
        tasks=self.api.get("/api/v1/control-room/my-assignments/").data["results"]
        self.assertEqual(len(tasks),1)
        self.assertEqual(tasks[0]["assignment_generation"],1)
        self.assertEqual(self.answer(pk,1,"accept").status_code,200)
        self.assertEqual(self.answer(pk,1,"accept").status_code,409)
        self.api.force_authenticate(user=self.manager)
        done=self.api.post(f"/api/v1/control-room/cases/{pk}/action/",{
            "action":"start_response","note":"Responder accepted; internal coordination begins.",
        },format="json")
        self.assertEqual(done.status_code,200,done.data)
        self.assertEqual(done.data["case"]["state"],"responding")
        self.assertEqual(ControlRoomEvent.objects.filter(case_id=pk,action="responder_accept").count(),1)

    def test_decline_triggers_manager_escalation_and_reassignment(self):
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        decline=self.answer(pk,1,"decline")
        self.assertEqual(decline.status_code,200,decline.data)
        escalation=ControlRoomAssignmentEscalation.objects.get(case_id=pk)
        self.assertEqual(escalation.reason,"declined")
        self.assertTrue(ControlRoomInboxMessage.objects.filter(
            recipient=self.manager,event_key="assignment-escalated:1").exists())
        self.assertTrue(ControlRoomInboxMessage.objects.filter(
            recipient=self.head,event_key="assignment-escalated:1").exists())
        self.assertFalse(ControlRoomInboxMessage.objects.filter(
            recipient=self.other_officer,event_key="assignment-escalated:1").exists())
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.manager_action(pk,"reassign",self.first_emp).status_code,400)
        result=self.manager_action(pk,"reassign",self.second_emp)
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["case"]["assignment_generation"],2)
        self.assertEqual(result.data["case"]["assignment_status"],"pending")
        escalation.refresh_from_db()
        self.assertIsNotNone(escalation.cleared_at)
        self.assertEqual(self.answer(pk,1,"accept",self.officer).status_code,404)
        self.assertEqual(self.answer(pk,2,"accept",self.replacement).status_code,200)
        self.api.force_authenticate(user=self.manager)
        result=self.api.post(f"/api/v1/control-room/cases/{pk}/action/",{
            "action":"start_response","note":"Replacement officer accepted the digital task.",
        },format="json")
        self.assertEqual(result.status_code,200,result.data)

    def test_timeout_is_idempotent_and_blocks_late_acceptance(self):
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        case=ControlRoomCase.objects.get(pk=pk)
        case.assignment_sent_at=timezone.now()-timedelta(minutes=20)
        case.assignment_due_at=timezone.now()-timedelta(minutes=15)
        case.save(update_fields=["assignment_sent_at","assignment_due_at"])
        first=scan_unanswered_assignments()
        second=scan_unanswered_assignments()
        self.assertEqual(first,{"unanswered_assignments":1})
        self.assertEqual(second,{"unanswered_assignments":0})
        self.assertEqual(ControlRoomAssignmentEscalation.objects.filter(case=case).count(),1)
        self.assertEqual(self.answer(pk,1,"accept").status_code,409)
        case.refresh_from_db()
        self.assertEqual(case.assignment_status,"overdue")
        self.assertEqual(AuditEvent.objects.filter(
            action="control_room_assignment_escalated").count(),1)
        self.assertEqual(ControlRoomInboxMessage.objects.filter(
            recipient=self.manager,event_key="assignment-escalated:1").count(),1)

    def test_cannot_respond_as_other_officer_or_after_grant_revocation(self):
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        self.assertEqual(self.answer(pk,1,"accept",self.other_officer).status_code,404)
        self.api.force_authenticate(user=self.other_officer)
        self.assertEqual(self.api.get("/api/v1/control-room/my-assignments/").data["results"],[])
        AccessGrant.objects.filter(user=self.officer).delete()
        self.api.force_authenticate(user=self.officer)
        self.assertEqual(self.api.get("/api/v1/control-room/my-assignments/").data["results"],[])
        self.assertEqual(self.answer(pk,1,"accept").status_code,403)

    def test_manager_cannot_assign_to_wrong_branch_or_without_user_grant(self):
        pk=self.initialize()
        self.assertEqual(self.manager_action(pk,"assign",self.outside_emp).status_code,404)
        AccessGrant.objects.filter(user=self.officer).delete()
        self.assertEqual(self.manager_action(pk,"assign",self.first_emp).status_code,400)
        self.assertEqual(ControlRoomCase.objects.get(pk=pk).state,"acknowledged")

    def test_expired_submission_creates_single_escalation_without_scan(self):
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        item=ControlRoomCase.objects.get(pk=pk)
        item.assignment_due_at=timezone.now()-timedelta(seconds=30)
        item.save(update_fields=["assignment_due_at"])
        self.assertEqual(self.answer(pk,1,"accept").status_code,409)
        self.assertEqual(self.answer(pk,1,"accept").status_code,409)
        self.assertEqual(ControlRoomAssignmentEscalation.objects.filter(case_id=pk).count(),1)
        self.assertEqual(ControlRoomCase.objects.get(pk=pk).assignment_status,"overdue")

    def test_escalation_queue_isolation_review_and_reassignment_history(self):
        pk = self.initialize()
        self.assertEqual(self.manager_action(pk, "assign", self.first_emp).status_code, 200)
        self.assertEqual(self.answer(pk, 1, "decline").status_code, 200)
        self.api.force_authenticate(user=self.manager)
        queue = self.api.get("/api/v1/control-room/assignment-escalations/",{
            "organisation":self.org.id,"branch":self.branch.id,
        })
        self.assertEqual(queue.status_code,200,queue.data)
        self.assertEqual(len(queue.data["results"]),1)
        entry = queue.data["results"][0]
        self.assertEqual(entry["case_id"],pk)
        self.assertEqual(entry["reason"],"declined")
        self.assertIsNone(entry["acknowledged_at"])
        url=f"/api/v1/control-room/assignment-escalations/{entry['id']}/acknowledge/"
        self.assertEqual(self.api.post(url,{"note":"too short"},format="json").status_code,400)
        review=self.api.post(url,{"note":"Supervisor reviewed and will assign backup."},format="json")
        self.assertEqual(review.status_code,200,review.data)
        self.assertIsNotNone(review.data["escalation"]["acknowledged_at"])
        self.assertEqual(self.api.post(url,{"note":"Repeated review must not overwrite."},format="json").status_code,409)
        self.assertEqual(self.manager_action(pk,"reassign",self.second_emp).status_code,200)
        self.assertEqual(
            self.api.get("/api/v1/control-room/assignment-escalations/").data["results"],[]
        )
        archive=self.api.get("/api/v1/control-room/assignment-escalations/?status=all")
        self.assertEqual(len(archive.data["results"]),1)
        self.assertIsNotNone(archive.data["results"][0]["cleared_at"])
        self.assertIsNotNone(archive.data["results"][0]["acknowledged_at"])
        self.assertEqual(self.api.post(url,{"note":"Already reassigned to backup."},format="json").status_code,409)
        self.assertEqual(
            AuditEvent.objects.filter(action="control_room_assignment_escalation_reviewed").count(),1
        )

    def test_escalation_queue_not_available_to_other_branches_or_revoked_manager(self):
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        self.answer(pk,1,"decline")
        esc=ControlRoomAssignmentEscalation.objects.get(case_id=pk)
        self.api.force_authenticate(user=self.other_officer)
        self.assertEqual(self.api.get("/api/v1/control-room/assignment-escalations/").data["results"],[])
        self.assertEqual(self.api.post(
            f"/api/v1/control-room/assignment-escalations/{esc.pk}/acknowledge/",
            {"note":"Attempt to review another branch's response."},format="json"
        ).status_code,404)
        self.api.force_authenticate(user=self.manager)
        AccessGrant.objects.filter(user=self.manager).delete()
        self.assertEqual(self.api.get("/api/v1/control-room/assignment-escalations/").data["results"],[])
        self.assertEqual(self.api.post(
            f"/api/v1/control-room/assignment-escalations/{esc.pk}/acknowledge/",
            {"note":"Access revoked from this manager account."},format="json"
        ).status_code,404)

    def test_responder_cannot_approve_their_own_escalation(self):
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        self.answer(pk,1,"decline")
        esc=ControlRoomAssignmentEscalation.objects.get(case_id=pk)
        self.assertEqual(self.api.post(
            f"/api/v1/control-room/assignment-escalations/{esc.pk}/acknowledge/",
            {"note":"I cannot review my own declined assignment."},format="json"
        ).status_code,403)
        esc.refresh_from_db()
        self.assertIsNone(esc.acknowledged_at)

    def test_bad_escalation_list_filters_are_rejected(self):
        self.assertEqual(self.api.get(
            "/api/v1/control-room/assignment-escalations/?status=invalid"
        ).status_code,400)
        self.assertEqual(self.api.get(
            "/api/v1/control-room/assignment-escalations/?branch=abc"
        ).status_code,400)

    def test_hq_escalation_only_once_and_only_company_wide_managers(self):
        from operations.control_room_assignment_service import scan_hq_escalations
        pk=self.initialize()
        self.assertEqual(self.manager_action(pk,"assign",self.first_emp).status_code,200)
        self.assertEqual(self.answer(pk,1,"decline").status_code,200)
        item=ControlRoomAssignmentEscalation.objects.get(case_id=pk)
        item.hq_due_at=timezone.now()-timedelta(minutes=1)
        item.save(update_fields=["hq_due_at"])
        result=scan_hq_escalations()
        repeat=scan_hq_escalations()
        self.assertEqual(result,{"head_office_escalations":1})
        self.assertEqual(repeat,{"head_office_escalations":0})
        item.refresh_from_db()
        self.assertIsNotNone(item.hq_escalated_at)
        self.assertEqual(item.hq_inbox_recipients,1)
        self.assertEqual(ControlRoomInboxMessage.objects.filter(
            recipient=self.head,event_key="hq-reassignment:1").count(),1)
        self.assertEqual(ControlRoomInboxMessage.objects.filter(
            recipient=self.manager,event_key="hq-reassignment:1").count(),0)
        self.assertEqual(ControlRoomInboxMessage.objects.filter(
            recipient=self.other_officer,event_key="hq-reassignment:1").count(),0)
        self.assertEqual(AuditEvent.objects.filter(
            action="control_room_assignment_escalated_to_hq").count(),1)
        self.api.force_authenticate(user=self.manager)
        row=self.api.get("/api/v1/control-room/assignment-escalations/").data["results"][0]
        self.assertIsNotNone(row["hq_escalated_at"])
        self.assertEqual(row["hq_inbox_recipients"],1)

    def test_hq_follows_up_even_when_branch_manager_has_reviewed_but_not_reassigned(self):
        from operations.control_room_assignment_service import scan_hq_escalations
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        self.answer(pk,1,"decline")
        item=ControlRoomAssignmentEscalation.objects.get(case_id=pk)
        self.api.force_authenticate(user=self.manager)
        review=self.api.post(
            f"/api/v1/control-room/assignment-escalations/{item.pk}/acknowledge/",
            {"note":"Review acknowledged; qualified replacement not yet assigned."},
            format="json",
        )
        self.assertEqual(review.status_code,200,review.data)
        item.hq_due_at=timezone.now()-timedelta(seconds=1)
        item.save(update_fields=["hq_due_at"])
        self.assertEqual(scan_hq_escalations()["head_office_escalations"],1)
        item.refresh_from_db()
        self.assertIsNotNone(item.acknowledged_at)
        self.assertIsNone(item.cleared_at)
        self.assertIsNotNone(item.hq_escalated_at)

    def test_reassignment_clears_pending_escalation_before_hq_deadline(self):
        from operations.control_room_assignment_service import scan_hq_escalations
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        self.answer(pk,1,"decline")
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.manager_action(pk,"reassign",self.second_emp).status_code,200)
        item=ControlRoomAssignmentEscalation.objects.get(case_id=pk)
        item.hq_due_at=timezone.now()-timedelta(minutes=1)
        item.save(update_fields=["hq_due_at"])
        self.assertEqual(scan_hq_escalations()["head_office_escalations"],0)
        self.assertFalse(ControlRoomInboxMessage.objects.filter(
            recipient=self.head,event_key="hq-reassignment:1").exists())

    def test_legacy_escalation_backfills_due_and_zero_hq_recipients_is_audited(self):
        from operations.control_room_assignment_service import scan_hq_escalations
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        self.answer(pk,1,"decline")
        item=ControlRoomAssignmentEscalation.objects.get(case_id=pk)
        item.created_at=timezone.now()-timedelta(hours=2)
        item.hq_due_at=None
        item.save(update_fields=["created_at","hq_due_at"])
        AccessGrant.objects.filter(user=self.head).delete()
        self.assertEqual(scan_hq_escalations()["head_office_escalations"],1)
        item.refresh_from_db()
        self.assertIsNotNone(item.hq_due_at)
        self.assertEqual(item.hq_inbox_recipients,0)
        self.assertIsNotNone(item.hq_escalated_at)
        self.assertEqual(scan_hq_escalations()["head_office_escalations"],0)

    def test_hq_notifications_never_leak_to_another_company(self):
        from operations.control_room_assignment_service import scan_hq_escalations
        other=Organisation.objects.create(name="Unrelated Security",slug="other-security")
        other_manager=get_user_model().objects.create_user("unrelated-hq",password="testing-only")
        AccessGrant.objects.create(user=other_manager,organisation=other,role="executive")
        pk=self.initialize()
        self.manager_action(pk,"assign",self.first_emp)
        self.answer(pk,1,"decline")
        item=ControlRoomAssignmentEscalation.objects.get(case_id=pk)
        item.hq_due_at=timezone.now()-timedelta(minutes=1)
        item.save(update_fields=["hq_due_at"])
        self.assertEqual(scan_hq_escalations()["head_office_escalations"],1)
        self.assertFalse(ControlRoomInboxMessage.objects.filter(
            recipient=other_manager,event_key="hq-reassignment:1").exists())

    def test_capacity_conflict_prevents_second_pending_assignment(self):
        pk=self.initialize()
        self.assertEqual(self.manager_action(pk,"assign",self.first_emp).status_code,200)
        other=Incident.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            reference="ASSIGN-002",title="Synthetic second case",description="Training only.",
            severity="medium",status="open",occurred_at=timezone.now())
        case=ControlRoomCase.objects.create(incident=other,opened_by=self.manager,state="acknowledged",acknowledged_at=timezone.now())
        denied=self.manager_action(case.pk,"assign",self.first_emp)
        self.assertEqual(denied.status_code,409,denied.data)
        self.assertEqual(self.manager_action(case.pk,"assign",self.second_emp).status_code,200)
        result=self.answer(pk,1,"accept")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["receipt"]["generation"],1)
        self.assertFalse(result.data["receipt"]["physical_arrival_verified"])
        self.assertEqual(ControlRoomEvent.objects.get(pk=result.data["receipt"]["event_id"]).action,"responder_accept")
