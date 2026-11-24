"""Backup roster isolation, ranking, audit and fail-closed eligibility."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, ControlRoomBackupResponder,
    Employee, Incident, Organisation, Region, Site,
)


class ControlRoomBackupTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User=get_user_model()
        cls.org=Organisation.objects.create(name="Coverage Training",slug="coverage-training")
        cls.rival=Organisation.objects.create(name="Rival Security",slug="rival-security")
        cls.accra=Branch.objects.create(organisation=cls.org,code="ACC",name="Accra")
        cls.takoradi=Branch.objects.create(organisation=cls.org,code="TAK",name="Takoradi")
        cls.rival_branch=Branch.objects.create(organisation=cls.rival,code="TAK",name="Other Branch")
        cls.region=Region.objects.create(organisation=cls.org,code="GA",name="Greater Accra")
        cls.client=Client.objects.create(organisation=cls.org,branch=cls.accra,name="Example Client")
        cls.site=Site.objects.create(organisation=cls.org,branch=cls.accra,client=cls.client,
            region=cls.region,code="GATE",name="Gate Security Post")
        cls.site2=Site.objects.create(organisation=cls.org,branch=cls.accra,client=cls.client,
            region=cls.region,code="LOBBY",name="Lobby Security Post")
        cls.manager=User.objects.create_user("coverage-manager",password="testing-only")
        cls.hq=User.objects.create_user("coverage-hq",password="testing-only")
        cls.sibling=User.objects.create_user("coverage-sibling",password="testing-only")
        cls.rival_manager=User.objects.create_user("coverage-rival",password="testing-only")
        cls.guard=User.objects.create_user("coverage-guard",password="testing-only")
        AccessGrant.objects.create(user=cls.manager,organisation=cls.org,branch=cls.accra,role="operations")
        AccessGrant.objects.create(user=cls.hq,organisation=cls.org,role="executive")
        AccessGrant.objects.create(user=cls.sibling,organisation=cls.org,branch=cls.takoradi,role="operations")
        AccessGrant.objects.create(user=cls.rival_manager,organisation=cls.rival,role="executive")
        AccessGrant.objects.create(user=cls.guard,organisation=cls.org,branch=cls.accra,role="guard")
        cls.people=[]
        for index in range(1,5):
            user=User.objects.create_user(f"coverage-officer-{index}",password="testing-only")
            AccessGrant.objects.create(user=user,organisation=cls.org,branch=cls.accra,role="supervisor")
            employee=Employee.objects.create(
                organisation=cls.org,branch=cls.accra,user=user,
                employee_number=f"COV-{index}",first_name=f"Officer{index}",
                last_name="Backup",role=Employee.Role.SUPERVISOR,
            )
            cls.people.append(employee)
        cls.outside=Employee.objects.create(
            organisation=cls.org,branch=cls.takoradi,user=cls.sibling,
            employee_number="TAK-01",first_name="Foreign",last_name="Officer",
            role=Employee.Role.SUPERVISOR,
        )
        cls.incident=Incident.objects.create(
            organisation=cls.org,branch=cls.accra,site=cls.site,
            reference="COV-INC-1",title="Fictional gate incident",
            description="Training-only",status=Incident.Status.OPEN,
            severity=Incident.Severity.HIGH,occurred_at=timezone.now(),
        )

    def setUp(self):
        self.api=APIClient()
        self.api.force_authenticate(user=self.manager)

    def create_backup(self,employee,rank=1,site=None,note="Approved backup coverage for this post."):
        return self.api.post("/api/v1/control-room/backups/",{
            "organisation":self.org.pk,"branch":self.accra.pk,
            "site":site.pk if site else None,
            "employee":employee.pk,"priority":rank,"note":note,
        },format="json")

    def options(self):
        return self.api.get("/api/v1/control-room/backup-options/",{
            "organisation":self.org.pk,
        })

    def roster(self,site=None):
        args={"organisation":self.org.pk,"branch":self.accra.pk}
        if site: args["site"]=site.pk
        return self.api.get("/api/v1/control-room/backups/",args)

    def suggestions(self,case):
        return self.api.get("/api/v1/control-room/backup-suggestions/",{"case":case})

    def open_case(self):
        result=self.api.post("/api/v1/control-room/cases/",{
            "incident":self.incident.pk,
            "note":"Open fictional case to verify backup responder eligibility.",
        },format="json")
        self.assertEqual(result.status_code,201,result.data)
        return result.data["case"]["id"]

    def test_branch_and_hq_options_respect_access_scope(self):
        response=self.options()
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual([x["id"] for x in response.data["branches"]],[self.accra.pk])
        self.assertEqual({x["id"] for x in response.data["sites"]},{self.site.pk,self.site2.pk})
        self.api.force_authenticate(user=self.hq)
        response=self.options()
        self.assertTrue({self.accra.pk,self.takoradi.pk}.issubset(
            {x["id"] for x in response.data["branches"]}
        ))
        self.assertTrue(all(
            Branch.objects.get(pk=x["id"]).organisation_id==self.org.pk
            for x in response.data["branches"]
        ))
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.options().data["branches"],[])
        self.assertEqual(self.create_backup(self.people[0]).status_code,404)

    def test_site_first_then_branch_fallback_then_other_eligible(self):
        branch=self.create_backup(self.people[0],rank=1)
        site=self.create_backup(self.people[1],rank=1,site=self.site)
        self.assertEqual(branch.status_code,201,branch.data)
        self.assertEqual(site.status_code,201,site.data)
        case=self.open_case()
        ranked=self.suggestions(case)
        self.assertEqual(ranked.status_code,200,ranked.data)
        ids=[x["id"] for x in ranked.data["results"]]
        self.assertEqual(ids[:2],[self.people[1].pk,self.people[0].pk])
        self.assertEqual(ranked.data["results"][0]["backup_scope"],"site")
        self.assertEqual(ranked.data["results"][1]["backup_scope"],"branch")
        self.assertTrue(all(not p["availability_verified"] for p in ranked.data["results"]))
        self.assertEqual(self.roster().data["results"][0]["employee"],self.people[0].pk)
        self.assertEqual(self.roster(self.site).data["results"][0]["employee"],self.people[1].pk)
        self.assertEqual(self.roster(self.site2).data["results"],[])

    def test_site_specific_priority_supersedes_branch_duplication(self):
        self.assertEqual(self.create_backup(self.people[0],rank=1).status_code,201)
        self.assertEqual(self.create_backup(self.people[0],rank=3,site=self.site).status_code,201)
        self.assertEqual(self.create_backup(self.people[1],rank=1,site=self.site).status_code,201)
        case=self.open_case()
        people=self.suggestions(case).data["results"]
        self.assertEqual(people[0]["id"],self.people[1].pk)
        self.assertEqual(people[1]["id"],self.people[0].pk)
        self.assertEqual([p["id"] for p in people].count(self.people[0].pk),1)
        self.assertEqual(people[1]["backup_priority"],3)

    def test_duplicate_priority_is_rejected_without_partial_changes(self):
        first=self.create_backup(self.people[0],rank=1)
        self.assertEqual(first.status_code,201)
        self.assertEqual(self.create_backup(self.people[1],rank=1).status_code,409)
        self.assertEqual(self.create_backup(self.people[0],rank=3).status_code,200)
        self.assertEqual(self.create_backup(self.people[1],rank=3).status_code,409)
        self.assertEqual(ControlRoomBackupResponder.objects.filter(active=True).count(),1)
        entry=ControlRoomBackupResponder.objects.get(active=True)
        self.assertEqual(entry.priority,3)
        self.assertEqual(AuditEvent.objects.filter(action="control_room_backup_saved").count(),2)

    def test_site_and_employee_from_another_branch_cannot_be_rostered(self):
        bad=self.api.post("/api/v1/control-room/backups/",{
            "organisation":self.org.pk,"branch":self.accra.pk,
            "site":self.site.pk,"employee":self.outside.pk,"priority":1,
            "note":"Attempt an invalid cross-branch responder.",
        },format="json")
        self.assertEqual(bad.status_code,404)
        outsider=Site.objects.create(
            organisation=self.org,branch=self.takoradi,
            client=Client.objects.create(organisation=self.org,branch=self.takoradi,name="Other"),
            region=self.region,code="TAK1",name="Takoradi Front",
        )
        bad=self.api.post("/api/v1/control-room/backups/",{
            "organisation":self.org.pk,"branch":self.accra.pk,
            "site":outsider.pk,"employee":self.people[0].pk,"priority":1,
            "note":"Attempt an invalid cross-branch site roster.",
        },format="json")
        self.assertEqual(bad.status_code,404)
        self.assertEqual(ControlRoomBackupResponder.objects.count(),0)

    def test_revoke_eligibility_then_disable_roster_with_audit(self):
        saved=self.create_backup(self.people[0])
        self.assertEqual(saved.status_code,201)
        key=saved.data["backup"]["id"]
        AccessGrant.objects.filter(user=self.people[0].user).delete()
        data=self.roster().data["results"][0]
        self.assertFalse(data["eligible_now"])
        case=self.open_case()
        ids=[p["id"] for p in self.suggestions(case).data["results"]]
        self.assertNotIn(self.people[0].pk,ids)
        disabled=self.api.post(f"/api/v1/control-room/backups/{key}/disable/",{
            "note":"Staff no longer has required access.",
        },format="json")
        self.assertEqual(disabled.status_code,200,disabled.data)
        self.assertEqual(self.roster().data["results"],[])
        self.assertEqual(ControlRoomBackupResponder.objects.get(pk=key).active,False)
        self.assertEqual(AuditEvent.objects.filter(action="control_room_backup_disabled").count(),1)
        self.assertEqual(self.api.post(f"/api/v1/control-room/backups/{key}/disable/",{
            "note":"Repeated deactivation cannot override audit."
        },format="json").status_code,409)

    def test_case_recommendations_exclude_existing_assignment(self):
        self.assertEqual(self.create_backup(self.people[0],rank=1).status_code,201)
        self.assertEqual(self.create_backup(self.people[1],rank=2).status_code,201)
        case=self.open_case()
        self.assertEqual(self.api.post(f"/api/v1/control-room/cases/{case}/action/",{
            "action":"acknowledge","note":"Approve this fictional response request.",
        },format="json").status_code,200)
        assignment=self.api.post(f"/api/v1/control-room/cases/{case}/action/",{
            "action":"assign","assigned_to":self.people[0].pk,
            "note":"Assign the first available authorized backup candidate.",
        },format="json")
        self.assertEqual(assignment.status_code,200,assignment.data)
        people=self.suggestions(case).data["results"]
        self.assertNotIn(self.people[0].pk,[p["id"] for p in people])
        self.assertEqual(people[0]["id"],self.people[1].pk)

    def test_cross_branch_guard_and_revoked_role_cannot_access_private_backups(self):
        saved=self.create_backup(self.people[0])
        self.assertEqual(saved.status_code,201)
        key=saved.data["backup"]["id"]
        case=self.open_case()
        for user in (self.sibling,self.rival_manager,self.guard):
            self.api.force_authenticate(user=user)
            self.assertEqual(self.roster().status_code,404)
            self.assertEqual(self.suggestions(case).status_code,404)
            self.assertEqual(self.api.post(f"/api/v1/control-room/backups/{key}/disable/",{
                "note":"Unauthorized manager tries to edit this roster.",
            },format="json").status_code,404)
        self.api.force_authenticate(user=self.manager)
        AccessGrant.objects.filter(user=self.manager).delete()
        self.assertEqual(self.roster().status_code,404)
        self.assertEqual(self.suggestions(case).status_code,404)

    def test_invalid_input_validation_and_inactive_employee(self):
        self.assertEqual(self.create_backup(self.people[0],rank=11).status_code,400)
        self.assertEqual(self.api.post("/api/v1/control-room/backups/",{
            "organisation":self.org.pk,"branch":self.accra.pk,
            "site":None,"employee":self.people[0].pk,"priority":1,
            "note":"tiny",
        },format="json").status_code,400)
        self.people[0].status=Employee.Status.SUSPENDED
        self.people[0].save(update_fields=["status"])
        self.assertEqual(self.create_backup(self.people[0],rank=1).status_code,400)
        self.assertEqual(ControlRoomBackupResponder.objects.count(),0)
