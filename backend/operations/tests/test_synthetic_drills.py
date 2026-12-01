import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from operations import models


class SyntheticDrillTests(TestCase):
    def setUp(self):
        self.demo=models.Organisation.objects.create(name="Synthetic drill demo",slug="icommand360-demo")
        self.branch=models.Branch.objects.get(organisation=self.demo,is_head_office=True)
        self.sibling=models.Branch.objects.create(organisation=self.demo,code="SIB",name="Synthetic sibling")
        self.live=models.Organisation.objects.create(name="Non-demo synthetic tenant",slug="non-demo-drill-test")
        self.live_branch=models.Branch.objects.get(organisation=self.live,is_head_office=True)
        U=get_user_model()
        self.author=U.objects.create_user("drill-author")
        self.hq=U.objects.create_user("drill-hq")
        self.other=U.objects.create_user("drill-other")
        self.live_user=U.objects.create_user("drill-live")
        for user,org,branch,role in ((self.author,self.demo,self.branch,"supervisor"),(self.hq,self.demo,None,"operations"),
            (self.other,self.demo,self.sibling,"operations"),(self.live_user,self.live,None,"admin")):
            models.AccessGrant.objects.create(organisation=org,user=user,branch=branch,role=role)
        self.api=APIClient();self.api.force_authenticate(self.author)
        self.root="/api/v1/control-room/drills/"
        self.body={"organisation":self.demo.pk,"branch":self.branch.pk,"version":1,"answers":[0,1,2,0],"submission_id":str(uuid.uuid4())}
    def submit(self):
        r=self.api.post(self.root,self.body,format="json")
        self.assertEqual(r.status_code,201,r.data)
        return r.data["id"]
    def decision(self,pk,decision="acknowledged"):
        return self.api.post(f"{self.root}{pk}/review/",{"organisation":self.demo.pk,"decision":decision},format="json")
    def test_server_scoring_and_replay_without_operational_mutation(self):
        r=self.api.get(self.root,{"organisation":self.demo.pk})
        self.assertTrue(r.data["eligible"])
        self.assertNotIn("correct",r.data["scenarios"][0])
        pk=self.submit()
        replay=self.api.post(self.root,self.body,format="json")
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(replay.data["score"],4)
        self.assertEqual(replay.data["id"],pk)
        self.assertEqual(self.api.post(self.root,{**self.body,"answers":[1,1,2,0]},format="json").status_code,409)
        self.assertEqual(self.decision(pk).status_code,403)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(self.root,{"organisation":self.demo.pk}).data["total"],0)
        self.assertEqual(self.api.post(self.root,{**self.body,"submission_id":str(uuid.uuid4())},format="json").status_code,404)
        self.api.force_authenticate(self.hq)
        self.assertEqual(self.decision(pk).status_code,200)
        self.assertTrue(self.decision(pk).data["replayed"])
        self.assertEqual(self.decision(pk,"repeat_recommended").status_code,409)
        self.assertEqual(models.SyntheticDrillAttempt.objects.count(),1)
        for model in (models.Incident,models.ControlRoomCase,models.ShiftAssignment,models.Payment):
            self.assertEqual(model.objects.count(),0)
    def test_non_demo_tenant_and_invalid_answers_are_denied(self):
        self.api.force_authenticate(self.live_user)
        self.assertFalse(self.api.get(self.root,{"organisation":self.live.pk}).data["eligible"])
        self.assertEqual(self.api.post(self.root,{**self.body,"organisation":self.live.pk,"branch":self.live_branch.pk},format="json").status_code,404)
        self.api.force_authenticate(self.author)
        self.assertEqual(self.api.post(self.root,{**self.body,"answers":[True,1,2,0]},format="json").status_code,400)
        self.assertEqual(self.api.post(self.root,{**self.body,"version":2},format="json").status_code,409)
        self.assertEqual(self.api.post(self.root,{**self.body,"score":4},format="json").status_code,400)
        self.assertEqual(models.SyntheticDrillAttempt.objects.count(),0)
    def test_review_rejects_stale_scope_and_changed_score(self):
        pk=self.submit()
        self.api.force_authenticate(self.hq)
        models.SyntheticDrillAttempt.objects.filter(pk=pk).update(score=0)
        self.assertEqual(self.decision(pk).status_code,409)
        models.SyntheticDrillAttempt.objects.filter(pk=pk).update(score=4)
        models.AccessGrant.objects.filter(user=self.author).delete()
        self.assertEqual(self.decision(pk).status_code,409)
        self.assertEqual(models.SyntheticDrillAttempt.objects.get(pk=pk).review_state,"pending")
