"""Incident evidence privacy, integrity, custody and two-person review."""
import base64
import os
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, ControlRoomCase, Employee,
    Incident, IncidentEvidence, Organisation, Region, Site,
)


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4"
    "////fwAJ+wP9fVIlVQAAAABJRU5ErkJggg=="
)


class IncidentEvidenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User=get_user_model()
        cls.org=Organisation.objects.create(name="Evidence Training Security",slug="evidence-training")
        cls.other_org=Organisation.objects.create(name="Other Company",slug="evidence-other")
        cls.accra=Branch.objects.create(organisation=cls.org,name="Accra",code="ACC")
        cls.takoradi=Branch.objects.create(organisation=cls.org,name="Takoradi",code="TAK")
        cls.region=Region.objects.create(organisation=cls.org,name="Greater Accra",code="GAR")
        cls.client=Client.objects.create(organisation=cls.org,branch=cls.accra,name="Mall Client")
        cls.site=Site.objects.create(
            organisation=cls.org,branch=cls.accra,client=cls.client,region=cls.region,
            name="Mall CCTV Control Post",code="MCP",
        )
        cls.manager=User.objects.create_user("evidence-manager",password="testing-only")
        cls.reviewer=User.objects.create_user("evidence-reviewer",password="testing-only")
        cls.sibling=User.objects.create_user("evidence-sibling",password="testing-only")
        cls.guard=User.objects.create_user("evidence-guard",password="testing-only")
        cls.foreign=User.objects.create_user("evidence-other-org",password="testing-only")
        AccessGrant.objects.create(user=cls.manager,organisation=cls.org,branch=cls.accra,role="operations")
        AccessGrant.objects.create(user=cls.reviewer,organisation=cls.org,role="executive")
        AccessGrant.objects.create(user=cls.sibling,organisation=cls.org,branch=cls.takoradi,role="operations")
        AccessGrant.objects.create(user=cls.guard,organisation=cls.org,branch=cls.accra,role="guard")
        AccessGrant.objects.create(user=cls.foreign,organisation=cls.other_org,role="executive")
        cls.incident=Incident.objects.create(
            organisation=cls.org,branch=cls.accra,site=cls.site,
            reference="EVID-INC-1",title="Fictional camera security incident",
            description="Synthetic incident evidence for security testing",
            occurred_at=timezone.now(),severity=Incident.Severity.HIGH,
            status=Incident.Status.OPEN,
        )

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="icommand-evidence-test-")
        self.addCleanup(self.temp.cleanup)
        override=self.settings(IC_EVIDENCE_ROOT=Path(self.temp.name))
        override.enable()
        self.addCleanup(override.disable)
        self.api=APIClient()
        self.api.force_authenticate(user=self.manager)
        response=self.api.post("/api/v1/control-room/cases/",{
            "incident":self.incident.pk,
            "note":"Create a fictional case for secure evidence testing.",
        },format="json")
        self.assertEqual(response.status_code,201,response.data)
        self.case_id=response.data["case"]["id"]
        self.path=f"/api/v1/control-room/cases/{self.case_id}/evidence/"

    @staticmethod
    def photo(name="gate.png",contents=PNG):
        return SimpleUploadedFile(name,contents,content_type="image/png")

    def submit_photo(self,filename="gate.png",data=PNG):
        return self.api.post(self.path,{
            "kind":"photo","title":"Fictional entry-camera snapshot",
            "description":"Illustrative evidence held for control-room verification.",
            "file":self.photo(filename,data),
        },format="multipart")

    def submit_pdf(self):
        return self.api.post(self.path,{
            "kind":"document","title":"Synthetic incident statement",
            "description":"PDF summary of a fictional security incident.",
            "file":SimpleUploadedFile("statement.pdf",b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF",content_type="application/pdf"),
        },format="multipart")

    def submit_cctv(self,**changes):
        data={
            "kind":"cctv_reference","title":"Security recorder channel reference",
            "description":"Footage held externally with the client's NVR.",
            "source_camera":"Camera C-04","source_reference":"NVR-01 channel 4 / clip C1440",
            "recorded_at":timezone.now().isoformat(),
        }
        data.update(changes)
        return self.api.post(self.path,data,format="json")

    def test_private_photo_upload_checksum_and_authorized_download(self):
        result=self.submit_photo()
        self.assertEqual(result.status_code,201,result.data)
        info=result.data["evidence"]
        self.assertEqual(info["kind"],"photo")
        self.assertEqual(info["status"],"pending")
        self.assertTrue(info["sha256"])
        self.assertEqual(info["byte_size"],len(PNG))
        self.assertTrue(info["has_attachment"])
        self.assertNotIn("storage_key",info)
        item=IncidentEvidence.objects.get(pk=info["id"])
        path=Path(settings.IC_EVIDENCE_ROOT)/item.storage_key
        self.assertTrue(path.is_file())
        self.assertEqual(path.read_bytes(),PNG)
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertNotIn("private-evidence",str(result.data))
        listing=self.api.get(self.path)
        self.assertEqual(listing.status_code,200)
        self.assertEqual(len(listing.data["results"]),1)
        dl=self.api.get(f"/api/v1/control-room/evidence/{item.pk}/download/")
        self.assertEqual(dl.status_code,200)
        self.assertEqual(b"".join(dl.streaming_content),PNG)
        self.assertIn("attachment",dl["Content-Disposition"].lower())
        self.assertEqual(dl["Cache-Control"],"private, no-store, max-age=0")
        self.assertEqual(dl["X-Content-Type-Options"],"nosniff")
        self.assertTrue(AuditEvent.objects.filter(
            resource="IncidentEvidence",resource_id=str(item.pk),
            action="control_room_evidence_downloaded"
        ).exists())

    def test_pdf_document_and_content_type_detection(self):
        response=self.submit_pdf()
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data["evidence"]["content_type"],"application/pdf")
        self.assertEqual(response.data["evidence"]["original_filename"],"statement.pdf")
        self.assertTrue(response.data["evidence"]["has_attachment"])

    def test_cctv_metadata_only_never_fetches_external_recorder(self):
        res=self.submit_cctv()
        self.assertEqual(res.status_code,201,res.data)
        item=IncidentEvidence.objects.get(pk=res.data["evidence"]["id"])
        self.assertEqual(item.kind,"cctv_reference")
        self.assertFalse(item.storage_key)
        self.assertIsNone(res.data["evidence"]["sha256"])
        self.assertEqual(res.data["evidence"]["source_camera"],"Camera C-04")
        self.assertEqual(self.api.get(
            f"/api/v1/control-room/evidence/{item.pk}/download/"
        ).status_code,404)
        self.assertFalse(list(Path(settings.IC_EVIDENCE_ROOT).rglob("*")))

    def test_cctv_reference_requires_valid_timestamp_and_no_external_url(self):
        self.assertEqual(self.submit_cctv(recorded_at="not-a-date").status_code,400)
        self.assertEqual(self.submit_cctv(source_reference="https://example.com/footage").status_code,400)
        self.assertEqual(self.submit_cctv(source_camera="").status_code,400)
        self.assertEqual(self.submit_cctv(
            recorded_at=(timezone.now()+timezone.timedelta(days=1)).isoformat()
        ).status_code,400)
        self.assertEqual(IncidentEvidence.objects.count(),0)

    def test_independent_review_and_final_verdict_are_immutable(self):
        photo=self.submit_photo()
        self.assertEqual(photo.status_code,201)
        key=photo.data["evidence"]["id"]
        url=f"/api/v1/control-room/evidence/{key}/review/"
        rejected=self.api.post(url,{"decision":"verified","note":"I reviewed my own attachment."},format="json")
        self.assertEqual(rejected.status_code,403)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.api.post(url,{"decision":"verified","note":"short"},format="json").status_code,400)
        accepted=self.api.post(url,{
            "decision":"verified","note":"Independent manager inspected the submitted file.",
        },format="json")
        self.assertEqual(accepted.status_code,200,accepted.data)
        self.assertEqual(accepted.data["evidence"]["reviewed_by"],self.reviewer.username)
        self.assertEqual(accepted.data["evidence"]["status"],"verified")
        repeat=self.api.post(url,{
            "decision":"rejected","note":"Unacceptable attempt to overwrite verification.",
        },format="json")
        self.assertEqual(repeat.status_code,409)
        row=IncidentEvidence.objects.get(pk=key)
        self.assertEqual(row.status,"verified")
        self.assertEqual(AuditEvent.objects.filter(
            action="control_room_evidence_reviewed",resource_id=str(key)
        ).count(),1)

    def test_rejected_evidence_is_preserved_in_custody(self):
        photo=self.submit_photo()
        key=photo.data["evidence"]["id"]
        item=IncidentEvidence.objects.get(pk=key)
        path=Path(settings.IC_EVIDENCE_ROOT)/item.storage_key
        self.api.force_authenticate(user=self.reviewer)
        rejected=self.api.post(f"/api/v1/control-room/evidence/{key}/review/",{
            "decision":"rejected","note":"Unclear synthetic image; do not rely on this attachment.",
        },format="json")
        self.assertEqual(rejected.status_code,200,rejected.data)
        self.assertEqual(rejected.data["evidence"]["status"],"rejected")
        self.assertEqual(path.read_bytes(),PNG)
        self.assertEqual(self.api.get(f"/api/v1/control-room/evidence/{key}/download/").status_code,200)

    def test_sibling_branch_guard_and_other_company_cannot_read_or_verify(self):
        photo=self.submit_photo()
        key=photo.data["evidence"]["id"]
        for user in (self.sibling,self.guard,self.foreign):
            self.api.force_authenticate(user=user)
            self.assertEqual(self.api.get(self.path).status_code,404)
            self.assertEqual(self.api.get(
                f"/api/v1/control-room/evidence/{key}/download/"
            ).status_code,404)
            self.assertEqual(self.api.post(
                f"/api/v1/control-room/evidence/{key}/review/",{
                    "decision":"verified","note":"Unauthorized validation of a foreign company file."
                },format="json"
            ).status_code,404)
            self.assertEqual(self.submit_cctv().status_code,404)
        self.api.force_authenticate(user=None)
        self.assertEqual(self.api.get(self.path).status_code,403)
        self.assertEqual(self.api.get(f"/api/v1/control-room/evidence/{key}/download/").status_code,403)

    def test_revoked_grant_revokes_download_and_review_immediately(self):
        photo=self.submit_photo()
        key=photo.data["evidence"]["id"]
        AccessGrant.objects.filter(user=self.manager).delete()
        self.assertEqual(self.api.get(self.path).status_code,404)
        self.assertEqual(self.api.get(f"/api/v1/control-room/evidence/{key}/download/").status_code,404)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.api.get(self.path).status_code,200)

    def test_tampered_disk_file_is_not_downloadable(self):
        photo=self.submit_photo()
        key=photo.data["evidence"]["id"]
        item=IncidentEvidence.objects.get(pk=key)
        path=Path(settings.IC_EVIDENCE_ROOT)/item.storage_key
        path.write_bytes(b"X" * item.byte_size)
        dl=self.api.get(f"/api/v1/control-room/evidence/{key}/download/")
        self.assertEqual(dl.status_code,400)
        self.assertFalse(AuditEvent.objects.filter(
            action="control_room_evidence_downloaded",resource_id=str(key)
        ).exists())

    def test_reject_mime_spoofing_and_unsafe_extensions_without_storage(self):
        for filename,blob in [
            ("image.exe",PNG),
            ("picture.png",b"not-a-valid-image"),
            ("picture.jpg",PNG),
        ]:
            response=self.submit_photo(filename,blob)
            self.assertEqual(response.status_code,400,response.data)
        pdf_as_photo=self.submit_photo("photo.pdf",b"%PDF-1.7\n%%EOF")
        self.assertEqual(pdf_as_photo.status_code,400)
        self.assertEqual(IncidentEvidence.objects.count(),0)
        self.assertFalse([p for p in Path(settings.IC_EVIDENCE_ROOT).rglob("*") if p.is_file()])

    def test_upload_size_limit_and_global_storage_limit(self):
        with self.settings(IC_EVIDENCE_FILE_MAX_BYTES=8):
            response=self.submit_photo()
            self.assertEqual(response.status_code,400)
        with self.settings(IC_EVIDENCE_GLOBAL_MAX_BYTES=10):
            response=self.submit_photo()
            self.assertEqual(response.status_code,400)
        self.assertFalse(IncidentEvidence.objects.exists())

    def test_evidence_metadata_writes_audited_without_content_disclosure(self):
        entry=self.submit_cctv()
        self.assertEqual(entry.status_code,201)
        key=entry.data["evidence"]["id"]
        audit=AuditEvent.objects.get(
            action="control_room_evidence_submitted",resource_id=str(key)
        )
        self.assertEqual(audit.organisation_id,self.org.pk)
        self.assertEqual(audit.changes["branch_id"],self.accra.pk)
        self.assertNotIn("source_reference",audit.changes)
        self.assertNotIn("source_camera",audit.changes)
        self.assertNotIn("storage_key",audit.changes)

    def test_corrupted_file_cannot_be_independently_verified(self):
        result=self.submit_photo()
        key=result.data["evidence"]["id"]
        item=IncidentEvidence.objects.get(pk=key)
        path=Path(settings.IC_EVIDENCE_ROOT)/item.storage_key
        path.write_bytes(b"A"*item.byte_size)
        self.api.force_authenticate(user=self.reviewer)
        verify=self.api.post(f"/api/v1/control-room/evidence/{key}/review/",{
            "decision":"verified",
            "note":"Independent inspection should reject a corrupted stored attachment.",
        },format="json")
        self.assertEqual(verify.status_code,400)
        item.refresh_from_db()
        self.assertEqual(item.status,"pending")
        rejected=self.api.post(f"/api/v1/control-room/evidence/{key}/review/",{
            "decision":"rejected",
            "note":"Attachment checksum no longer matches the recorded intake digest.",
        },format="json")
        self.assertEqual(rejected.status_code,200,rejected.data)
        self.assertEqual(rejected.data["evidence"]["status"],"rejected")

    def test_symlinked_private_file_is_not_downloadable(self):
        result=self.submit_photo()
        key=result.data["evidence"]["id"]
        item=IncidentEvidence.objects.get(pk=key)
        location=Path(settings.IC_EVIDENCE_ROOT)/item.storage_key
        location.unlink()
        location.symlink_to("/etc/hosts")
        response=self.api.get(f"/api/v1/control-room/evidence/{key}/download/")
        self.assertEqual(response.status_code,400)

    def test_case_limit_40_records_and_no_41st_record(self):
        from django.db import transaction
        records=[]
        for index in range(40):
            records.append(IncidentEvidence(
                case_id=self.case_id,kind="cctv_reference",
                title=f"Clip {index}",description="Fictional recorder evidence reference",
                source_camera="Camera-02",source_reference=f"Clip-{index}",
                recorded_at=timezone.now(),submitted_by=self.manager
            ))
        with transaction.atomic():
            IncidentEvidence.objects.bulk_create(records)
        response=self.submit_cctv()
        self.assertEqual(response.status_code,409,response.data)
        self.assertEqual(IncidentEvidence.objects.count(),40)
