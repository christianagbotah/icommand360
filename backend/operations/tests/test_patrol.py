from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.cache import cache
from django.test import TestCase,override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, Deployment, Employee, Organisation,
    PatrolCheckpoint, PatrolRound, PatrolRoute, PatrolVisit, Region, Site, PostVerifierDevice, PostProofChallenge,
)


class PatrolWorkflowsTests(TestCase):
    def setUp(self):
        # Isolate DRF rate-limit cache across cases without disabling production throttling.
        cache.clear()
        User = get_user_model()
        self.org = Organisation.objects.create(name="Training Security", slug="training-security")
        self.other_org = Organisation.objects.create(name="Different Security", slug="different-security")
        self.branch = Branch.objects.create(organisation=self.org, code="ACC", name="Accra")
        self.other_branch = Branch.objects.create(organisation=self.org, code="TAK", name="Takoradi")
        self.region = Region.objects.create(organisation=self.org, code="GAR", name="Greater Accra")
        client = Client.objects.create(organisation=self.org, branch=self.branch, name="Training Client")
        self.site = Site.objects.create(organisation=self.org, branch=self.branch, client=client,
                                        region=self.region, name="Demo Gate", code="GATE")
        self.manager = User.objects.create_user("operations_manager", password="test-only")
        self.other_manager = User.objects.create_user("other_manager", password="test-only")
        self.guard = User.objects.create_user("patrol_guard", password="test-only")
        self.other_guard = User.objects.create_user("other_patrol_guard", password="test-only")
        AccessGrant.objects.create(user=self.manager, organisation=self.org, branch=self.branch, role="operations")
        AccessGrant.objects.create(user=self.other_manager, organisation=self.org, branch=self.other_branch, role="operations")
        AccessGrant.objects.create(user=self.guard, organisation=self.org, branch=self.branch, role="guard")
        AccessGrant.objects.create(user=self.other_guard, organisation=self.org, branch=self.branch, role="guard")
        self.officer = Employee.objects.create(organisation=self.org, branch=self.branch,
            user=self.guard, employee_number="G001", first_name="Ama", last_name="Test", role="guard")
        self.other_officer = Employee.objects.create(organisation=self.org, branch=self.branch,
            user=self.other_guard, employee_number="G002", first_name="Kojo", last_name="Test", role="guard")
        today = timezone.localdate()
        Deployment.objects.create(organisation=self.org, branch=self.branch, site=self.site,
            employee=self.officer, starts_on=today-timedelta(days=3), status="active")
        self.api = APIClient()
        self.api.force_authenticate(user=self.manager)
        self.start = timezone.now() + timedelta(minutes=5)
        self.end = self.start + timedelta(hours=2)

    def route(self):
        response = self.api.post("/api/v1/patrol/routes/", {
            "organisation": self.org.pk, "branch": self.branch.pk,
            "site": self.site.pk, "name": "Perimeter sweep", "code": "PERIM-01",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def checkpoint(self, route_id, name):
        response = self.api.post(f"/api/v1/patrol/routes/{route_id}/checkpoints/", {
            "name": name, "instructions": "Observe and record any issue.",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"], response.data["checkpoint_code_once"]

    def schedule(self, route_id):
        response = self.api.post("/api/v1/patrol/rounds/", {
            "route": route_id, "officer": self.officer.pk,
            "scheduled_start": self.start.isoformat(), "scheduled_end": self.end.isoformat(),
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def test_route_and_checkpoints_have_no_public_codes(self):
        route_id = self.route()
        checkpoint_id, secret = self.checkpoint(route_id, "North gate")
        checkpoint = PatrolCheckpoint.objects.get(pk=checkpoint_id)
        self.assertNotEqual(checkpoint.code_hash, secret)
        self.assertTrue(check_password(secret, checkpoint.code_hash))
        result = self.api.get("/api/v1/patrol/routes/?organisation="+str(self.org.pk))
        self.assertEqual(result.status_code,200)
        self.assertEqual(len(result.data["results"]),1)
        self.assertEqual(result.data["results"][0]["checkpoints"][0]["name"],"North gate")
        self.assertNotIn(secret, str(result.data))
        self.assertNotIn("code_hash",str(result.data))

    def test_manager_cannot_create_or_see_sibling_branch_route(self):
        self.api.force_authenticate(user=self.other_manager)
        res = self.api.post("/api/v1/patrol/routes/", {
            "organisation": self.org.pk, "branch": self.branch.pk, "site": self.site.pk,
            "code": "FORBIDDEN", "name": "Forbidden route",
        }, format="json")
        self.assertEqual(res.status_code,403)
        self.api.force_authenticate(user=self.manager)
        self.route()
        self.api.force_authenticate(user=self.other_manager)
        self.assertEqual(self.api.get("/api/v1/patrol/routes/").data["results"], [])

    def test_guard_cannot_manage_routes(self):
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.api.get("/api/v1/patrol/routes/").data["results"],[])
        self.assertEqual(self.api.post("/api/v1/patrol/routes/", {
            "organisation": self.org.pk, "branch": self.branch.pk, "site": self.site.pk,
            "code": "GUARD-01", "name": "Unauthorized route",
        },format="json").status_code,403)

    def test_schedule_requires_deployment_and_active_officer_login(self):
        route_id = self.route()
        self.checkpoint(route_id, "North gate")
        response = self.api.post("/api/v1/patrol/rounds/", {
            "route": route_id, "officer": self.other_officer.pk,
            "scheduled_start": self.start.isoformat(), "scheduled_end": self.end.isoformat(),
        },format="json")
        self.assertEqual(response.status_code,400)
        self.assertEqual(PatrolRound.objects.count(),0)

    def test_ordered_guard_checkpoints_and_completion_with_audit(self):
        route_id = self.route()
        first_id, first_code = self.checkpoint(route_id, "North gate")
        second_id, second_code = self.checkpoint(route_id, "Control room")
        round_id = self.schedule(route_id)
        self.assertEqual(self.api.post(f"/api/v1/patrol/routes/{route_id}/checkpoints/", {
            "name":"Frozen checkpoint"
        }, format="json").status_code,400)
        self.api.force_authenticate(user=self.guard)
        own = self.api.get("/api/v1/patrol/my-rounds/")
        self.assertEqual(len(own.data["results"]),1)
        self.assertEqual(own.data["results"][0]["total_count"],2)
        self.assertNotIn(first_code,str(own.data))
        start = self.api.post(f"/api/v1/patrol/rounds/{round_id}/start/",{},format="json")
        self.assertEqual(start.status_code,200,start.data)
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/finish/",{},format="json").status_code,409)
        self.assertEqual(self.api.post(
            f"/api/v1/patrol/rounds/{round_id}/checkpoints/{second_id}/verify/",
            {"code":second_code},format="json").status_code,409)
        self.assertEqual(self.api.post(
            f"/api/v1/patrol/rounds/{round_id}/checkpoints/{first_id}/verify/",
            {"code":"000000000000"},format="json").status_code,403)
        visited = self.api.post(f"/api/v1/patrol/rounds/{round_id}/checkpoints/{first_id}/verify/",
                                {"code":first_code,"note":"Loose gate latch","needs_attention":True},format="json")
        self.assertEqual(visited.status_code,200,visited.data)
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/checkpoints/{first_id}/verify/",
                                       {"code":first_code},format="json").status_code,409)
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/checkpoints/{second_id}/verify/",
                                       {"code":second_code},format="json").status_code,200)
        finished = self.api.post(f"/api/v1/patrol/rounds/{round_id}/finish/",{},format="json")
        self.assertEqual(finished.status_code,200,finished.data)
        self.assertEqual(finished.data["exceptions"],1)
        self.assertEqual(PatrolVisit.objects.filter(round_id=round_id).count(),2)
        self.assertEqual(AuditEvent.objects.filter(action="patrol_checkpoint_recorded").count(),2)
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/finish/",{},format="json").status_code,409)

    def test_other_guard_cannot_act_on_round(self):
        route_id = self.route()
        checkpoint_id, code = self.checkpoint(route_id, "North gate")
        round_id = self.schedule(route_id)
        self.api.force_authenticate(user=self.other_guard)
        self.assertEqual(self.api.get("/api/v1/patrol/my-rounds/").data["results"],[])
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/start/",{},format="json").status_code,404)
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/checkpoints/{checkpoint_id}/verify/",
                                       {"code":code},format="json").status_code,404)

    def test_checkpoint_rotation_not_during_scheduled_round(self):
        route_id = self.route()
        checkpoint_id, original = self.checkpoint(route_id, "North gate")
        response = self.api.post(f"/api/v1/patrol/routes/{route_id}/checkpoints/{checkpoint_id}/rotate/",{},format="json")
        self.assertEqual(response.status_code,200,response.data)
        self.assertNotEqual(response.data["checkpoint_code_once"], original)
        self.assertFalse(check_password(original, PatrolCheckpoint.objects.get(pk=checkpoint_id).code_hash))
        self.schedule(route_id)
        self.assertEqual(self.api.post(
            f"/api/v1/patrol/routes/{route_id}/checkpoints/{checkpoint_id}/rotate/",
            {},format="json").status_code,400)

    def test_deny_unauthenticated_and_failed_grants(self):
        route_id = self.route()
        self.checkpoint(route_id, "North gate")
        round_id = self.schedule(route_id)
        self.api.force_authenticate(user=None)
        self.assertIn(self.api.get("/api/v1/patrol/my-rounds/").status_code,(401,403))
        self.api.force_authenticate(user=self.guard)
        AccessGrant.objects.filter(user=self.guard).delete()
        self.assertEqual(self.api.get("/api/v1/patrol/my-rounds/").data["results"], [])
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/start/",{},format="json").status_code,403)

    def test_offline_patrol_claim_is_not_a_checkpoint_or_start_record(self):
        from operations.models import OfflineDutyReceipt
        route_id=self.route()
        self.checkpoint(route_id,"North gate")
        round_id=self.schedule(route_id)
        self.api.force_authenticate(user=self.guard)
        ticket=self.api.post("/api/v1/offline-duty/prepare/",{"kind":"patrol","target_id":round_id,"action":"start"},format="json")
        self.assertEqual(ticket.status_code,201,ticket.data)
        result=self.api.post("/api/v1/offline-duty/sync/",{"ticket":ticket.data["ticket"],"claimed_at":timezone.now().isoformat()},format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.assertEqual(PatrolRound.objects.get(pk=round_id).status,"scheduled")
        self.assertEqual(PatrolVisit.objects.count(),0)
        self.assertEqual(OfflineDutyReceipt.objects.count(),1)
        self.api.force_authenticate(user=self.other_manager)
        self.assertEqual(self.api.get("/api/v1/offline-duty/review/").data["total"],0)
        AccessGrant.objects.filter(user=self.guard).delete()
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.api.get("/api/v1/patrol/my-rounds/").data["results"],[])

    def test_durable_checkpoint_attempt_limit_survives_cache_reset(self):
        route_id=self.route()
        checkpoint,code=self.checkpoint(route_id,"Gate")
        round_id=self.schedule(route_id)
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/start/",{},format="json").status_code,200)
        path=f"/api/v1/patrol/rounds/{round_id}/checkpoints/{checkpoint}/verify/"
        wrong="000000000000" if code!="000000000000" else "111111111111"
        for _ in range(5):
            self.assertEqual(self.api.post(path,{"code":wrong},format="json").status_code,403)
        cache.clear()
        blocked=self.api.post(path,{"code":code},format="json")
        self.assertEqual(blocked.status_code,429,blocked.data)
        self.assertEqual(PatrolVisit.objects.count(),0)
        self.assertEqual(AuditEvent.objects.filter(action="patrol_checkpoint_denied").count(),5)
        self.assertNotIn(wrong,str(list(AuditEvent.objects.filter(action="patrol_checkpoint_denied").values("changes"))))
        AuditEvent.objects.filter(action="patrol_checkpoint_denied").update(occurred_at=timezone.now()-timedelta(minutes=16))
        self.assertEqual(self.api.post(path,{"code":code},format="json").status_code,200)

    def test_revoked_deployment_prevents_checkpoint_recording(self):
        route_id=self.route()
        point,code=self.checkpoint(route_id,"Gate")
        round_id=self.schedule(route_id)
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/start/",{},format="json").status_code,200)
        Deployment.objects.filter(employee=self.officer).update(status="ended")
        result=self.api.post(f"/api/v1/patrol/rounds/{round_id}/checkpoints/{point}/verify/",{"code":code},format="json")
        self.assertEqual(result.status_code,403,result.data)
        self.assertEqual(PatrolVisit.objects.count(),0)

    def _paired_proof_fixture(self):
        import base64
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
        self.api.force_authenticate(user=self.manager)
        route=self.route()
        cp,code=self.checkpoint(route,"Synthetic verifier post")
        round_id=self.schedule(route)
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/start/",{},format="json").status_code,200)
        self.assertEqual(self.api.post(f"/api/v1/patrol/rounds/{round_id}/checkpoints/{cp}/verify/",{"code":code},format="json").status_code,200)
        visit=PatrolVisit.objects.get(round_id=round_id,checkpoint_id=cp)
        User=get_user_model()
        verifier=User.objects.create_user("synthetic-paired-supervisor")
        supervisor=Employee.objects.create(organisation=self.org,branch=self.branch,user=verifier,
            employee_number="VERIFY-1",first_name="Synthetic",last_name="Supervisor",role="supervisor")
        AccessGrant.objects.create(user=verifier,organisation=self.org,branch=self.branch,role="supervisor")
        Deployment.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            employee=supervisor,starts_on=timezone.localdate(),status="active")
        hq=User.objects.create_user("synthetic-proof-hq")
        AccessGrant.objects.create(user=hq,organisation=self.org,role="executive")
        private=Ed25519PrivateKey.generate()
        public=base64.urlsafe_b64encode(private.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode().rstrip("=")
        root="/api/v1/patrol/post-verifiers/"
        self.api.force_authenticate(user=self.manager)
        paired=self.api.post(root,{"site":self.site.pk,"label":"Synthetic device","verifier":verifier.username,
            "public_key":public,"approval_reference":"SYNTHETIC-001"},format="json")
        self.assertEqual(paired.status_code,201,paired.data)
        device=paired.data["id"]
        review={"action":"approve","note":"Synthetic independent pairing review."}
        self.assertEqual(self.api.post(f"{root}{device}/decision/",review,format="json").status_code,403)
        self.api.force_authenticate(user=self.other_manager)
        self.assertEqual(self.api.post(f"{root}{device}/decision/",review,format="json").status_code,404)
        self.api.force_authenticate(user=hq)
        self.assertEqual(self.api.post(f"{root}{device}/decision/",review,format="json").status_code,200)
        return visit,device,private,verifier

    @override_settings(IC_POST_PROOF_ENABLED=True)
    def test_independent_paired_proof_is_single_use_and_scope_bound(self):
        import base64
        visit,device,key,verifier=self._paired_proof_fixture()
        root="/api/v1/patrol/post-proofs/"
        self.api.force_authenticate(user=self.guard)
        result=self.api.post(root,{"visit":visit.pk,"device":device},format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.assertTrue(self.api.post(root,{"visit":visit.pk,"device":device},format="json").data["replayed"])
        message=result.data["message"].encode("ascii")
        signature=base64.urlsafe_b64encode(key.sign(message)).decode().rstrip("=")
        path=f"{root}{result.data['challenge']}/confirm/"
        self.assertEqual(self.api.post(path,{"signature":signature},format="json").status_code,404)
        self.api.force_authenticate(user=self.other_guard)
        self.assertEqual(self.api.post(path,{"signature":signature},format="json").status_code,404)
        self.api.force_authenticate(user=verifier)
        self.assertEqual(self.api.post(path,{"signature":"A"*86},format="json").status_code,403)
        confirmed=self.api.post(path,{"signature":signature},format="json")
        self.assertEqual(confirmed.status_code,200,confirmed.data)
        self.assertFalse(confirmed.data["physical_presence_verified"])
        self.assertEqual(self.api.post(path,{"signature":signature},format="json").status_code,409)
        self.assertEqual(PostProofChallenge.objects.filter(consumed_at__isnull=False).count(),1)
        self.assertEqual(PatrolVisit.objects.count(),1)

    @override_settings(IC_POST_PROOF_ENABLED=True)
    def test_revoked_device_and_expiry_refuse_confirmation(self):
        import base64
        visit,device,key,verifier=self._paired_proof_fixture()
        root="/api/v1/patrol/post-proofs/"
        self.api.force_authenticate(user=self.guard)
        issued=self.api.post(root,{"visit":visit.pk,"device":device},format="json")
        self.assertEqual(issued.status_code,201,issued.data)
        sig=base64.urlsafe_b64encode(key.sign(issued.data["message"].encode("ascii"))).decode().rstrip("=")
        path=f"{root}{issued.data['challenge']}/confirm/"
        PostProofChallenge.objects.filter(public_id=issued.data["challenge"]).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.api.force_authenticate(user=verifier)
        self.assertEqual(self.api.post(path,{"signature":sig},format="json").status_code,409)
        self.api.force_authenticate(user=self.guard)
        issued=self.api.post(root,{"visit":visit.pk,"device":device},format="json")
        sig=base64.urlsafe_b64encode(key.sign(issued.data["message"].encode("ascii"))).decode().rstrip("=")
        self.api.force_authenticate(user=self.manager)
        revoked=self.api.post(f"/api/v1/patrol/post-verifiers/{device}/decision/",{"action":"revoke","note":"Synthetic device revocation approved."},format="json")
        self.assertEqual(revoked.status_code,200,revoked.data)
        self.api.force_authenticate(user=verifier)
        self.assertEqual(self.api.post(f"{root}{issued.data['challenge']}/confirm/",{"signature":sig},format="json").status_code,403)
        self.assertFalse(PostProofChallenge.objects.filter(consumed_at__isnull=False).exists())

    @override_settings(IC_POST_PROOF_ENABLED=False)
    def test_post_proof_default_off(self):
        self.assertFalse(self.api.get("/api/v1/patrol/post-verifiers/").data["enabled"])
        self.assertEqual(self.api.post("/api/v1/patrol/post-verifiers/",{},format="json").status_code,403)
