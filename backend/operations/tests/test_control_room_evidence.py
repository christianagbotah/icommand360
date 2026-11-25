"""Incident evidence privacy, integrity, custody and two-person review."""
import base64
import os
import tempfile
from unittest.mock import patch
from django.core.management import call_command
from django.core.management.base import CommandError
from io import StringIO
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
        override=self.settings(
            IC_EVIDENCE_ROOT=Path(self.temp.name),
            IC_EVIDENCE_CLAMD_SOCKET="/tmp/icommand-test-clamd.sock",
            IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS=True,
        )
        override.enable()
        self.addCleanup(override.disable)
        # Existing positive-custody tests use a simulated clean scanner.
        # Unit tests do not invoke the installed or external ClamAV daemon.
        fake_scan=patch(
            "operations.control_room_evidence_views.scan_stream",
            return_value=("clean","Test ClamAV fixture"),
        )
        fake_scan.start()
        self.addCleanup(fake_scan.stop)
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

    def test_real_company_file_upload_blocked_until_scanner_configured(self):
        with self.settings(IC_EVIDENCE_CLAMD_SOCKET=""):
            result=self.submit_photo()
        self.assertEqual(result.status_code,503,result.data)
        self.assertFalse(IncidentEvidence.objects.exists())
        reference=self.submit_cctv()
        self.assertEqual(reference.status_code,201,reference.data)
        self.assertEqual(reference.data["evidence"]["scan_status"],"not_applicable")

    def test_failed_scan_quarantines_file_even_when_review_was_requested(self):
        with patch(
            "operations.control_room_evidence_views.scan_stream",
            return_value=("error","Test socket failure"),
        ):
            result=self.submit_photo()
        self.assertEqual(result.status_code,201,result.data)
        self.assertEqual(result.data["evidence"]["scan_status"],"error")
        key=result.data["evidence"]["id"]
        self.assertEqual(
            self.api.get(f"/api/v1/control-room/evidence/{key}/download/").status_code,
            423,
        )
        self.api.force_authenticate(user=self.reviewer)
        denied=self.api.post(f"/api/v1/control-room/evidence/{key}/review/",{
            "decision":"verified",
            "note":"No unscanned or failed scan must pass independent verification.",
        },format="json")
        self.assertEqual(denied.status_code,409)
        rejected=self.api.post(f"/api/v1/control-room/evidence/{key}/review/",{
            "decision":"rejected",
            "note":"No safe malware verdict was available for this upload.",
        },format="json")
        self.assertEqual(rejected.status_code,200,rejected.data)
        self.assertEqual(rejected.data["evidence"]["status"],"rejected")
        self.assertTrue(IncidentEvidence.objects.filter(pk=key,scan_status="error").exists())
        self.assertFalse(AuditEvent.objects.filter(
            action="control_room_evidence_downloaded",resource_id=str(key)
        ).exists())

    def test_demo_upload_quarantines_when_no_scanner_is_installed(self):
        # The demo is the only allowed tenant for scanner-less synthetic uploads.
        self.org.slug="icommand360-demo"
        self.org.save(update_fields=["slug"])
        with self.settings(IC_EVIDENCE_CLAMD_SOCKET=""):
            with patch(
                "operations.control_room_evidence_views.scan_stream",
                return_value=("unscanned",""),
            ):
                uploaded=self.submit_photo()
        self.assertEqual(uploaded.status_code,201,uploaded.data)
        key=uploaded.data["evidence"]["id"]
        self.assertEqual(uploaded.data["evidence"]["scan_status"],"unscanned")
        self.assertEqual(
            self.api.get(f"/api/v1/control-room/evidence/{key}/download/").status_code,
            423,
        )

    def test_malware_detection_cannot_be_downloaded_or_verified(self):
        with patch(
            "operations.control_room_evidence_views.scan_stream",
            return_value=("infected","Test virus signature"),
        ):
            uploaded=self.submit_pdf()
        self.assertEqual(uploaded.status_code,201,uploaded.data)
        key=uploaded.data["evidence"]["id"]
        self.assertEqual(uploaded.data["evidence"]["scan_status"],"infected")
        self.assertEqual(
            self.api.get(f"/api/v1/control-room/evidence/{key}/download/").status_code,423
        )
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.api.post(f"/api/v1/control-room/evidence/{key}/review/",{
            "decision":"verified","note":"Malware flagged attachments cannot be marked safe.",
        },format="json").status_code,409)

    def test_command_dry_run_and_rescan_quarantined_file_are_audited(self):
        from operations.control_room_evidence_scan import ENGINE
        with patch(
            "operations.control_room_evidence_views.scan_stream",
            return_value=("error",ENGINE),
        ):
            uploaded=self.submit_photo()
        key=uploaded.data["evidence"]["id"]
        output=StringIO()
        call_command("scan_incident_evidence",stdout=output)
        self.assertIn("dry_run selected=1",output.getvalue())
        with patch(
            "operations.management.commands.scan_incident_evidence.scan_stream",
            return_value=("clean",ENGINE),
        ):
            output=StringIO()
            call_command("scan_incident_evidence",apply=True,limit=20,stdout=output)
            self.assertIn("clean=1",output.getvalue())
        item=IncidentEvidence.objects.get(pk=key)
        self.assertEqual(item.scan_status,"clean")
        self.assertEqual(self.api.get(
            f"/api/v1/control-room/evidence/{key}/download/"
        ).status_code,200)
        self.assertEqual(AuditEvent.objects.filter(
            action="control_room_evidence_malware_scan",resource_id=str(key)
        ).count(),1)
        with self.settings(IC_EVIDENCE_CLAMD_SOCKET=""):
            with self.assertRaises(CommandError):
                call_command("scan_incident_evidence",apply=True)

    def test_corporate_legal_hold_and_retention_review_never_delete_bytes(self):
        uploaded=self.submit_photo()
        self.assertEqual(uploaded.status_code,201)
        key=uploaded.data["evidence"]["id"]
        original=IncidentEvidence.objects.get(pk=key)
        location=Path(settings.IC_EVIDENCE_ROOT)/original.storage_key
        endpoint=f"/api/v1/control-room/evidence/{key}/custody/"
        self.assertEqual(self.api.post(endpoint,{
            "action":"place_hold","note":"Branch manager may not place a corporate legal hold.",
        },format="json").status_code,404)
        self.api.force_authenticate(user=self.reviewer)
        placed=self.api.post(endpoint,{
            "action":"place_hold","note":"Preserve incident evidence pending headquarters review.",
        },format="json")
        self.assertEqual(placed.status_code,200,placed.data)
        self.assertTrue(placed.data["evidence"]["legal_hold"])
        self.assertEqual(placed.data["evidence"]["legal_hold_by"],self.reviewer.username)
        self.assertEqual(self.api.post(endpoint,{
            "action":"place_hold","note":"A duplicate hold should not be recorded.",
        },format="json").status_code,409)
        review_day=(timezone.now()+timezone.timedelta(days=365)).date().isoformat()
        review=self.api.post(endpoint,{
            "action":"set_retention_review","review_on":review_day,
            "note":"Annual custody review date; no automatic destruction.",
        },format="json")
        self.assertEqual(review.status_code,200,review.data)
        self.assertEqual(review.data["evidence"]["retention_review_on"],review_day)
        self.assertTrue(location.is_file())
        self.assertEqual(location.read_bytes(),PNG)
        released=self.api.post(endpoint,{
            "action":"release_hold","note":"Head office authorizes release of the legal hold; preserve file.",
        },format="json")
        self.assertEqual(released.status_code,200,released.data)
        self.assertFalse(released.data["evidence"]["legal_hold"])
        self.assertTrue(location.is_file())
        self.assertEqual(AuditEvent.objects.filter(
            action="control_room_evidence_custody",resource_id=str(key)
        ).count(),3)

    def test_custody_isolation_revocation_and_invalid_date(self):
        uploaded=self.submit_photo()
        key=uploaded.data["evidence"]["id"]
        endpoint=f"/api/v1/control-room/evidence/{key}/custody/"
        for user in (self.sibling,self.guard,self.foreign,self.manager):
            self.api.force_authenticate(user=user)
            self.assertEqual(self.api.post(endpoint,{
                "action":"place_hold","note":"Unauthorized custody request must be denied.",
            },format="json").status_code,404)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.api.post(endpoint,{
            "action":"set_retention_review","review_on":"2020-01-01",
            "note":"Historical date should be denied for new retention review.",
        },format="json").status_code,400)
        self.assertEqual(self.api.post(endpoint,{
            "action":"release_hold","note":"No hold is active to be released.",
        },format="json").status_code,409)
        AccessGrant.objects.filter(user=self.reviewer).delete()
        self.assertEqual(self.api.post(endpoint,{
            "action":"place_hold","note":"Revoked headquarters access must fail.",
        },format="json").status_code,404)

    def test_scanner_adapter_denies_unavailable_or_unrecognized_verdicts(self):
        import io
        from operations.control_room_evidence_scan import scan_stream
        with self.settings(IC_EVIDENCE_CLAMD_SOCKET=""):
            self.assertEqual(scan_stream(io.BytesIO(PNG))[0],"unscanned")
        with self.settings(IC_EVIDENCE_CLAMD_SOCKET="relative.sock"):
            self.assertEqual(scan_stream(io.BytesIO(PNG))[0],"error")
        with self.settings(IC_EVIDENCE_CLAMD_SOCKET="/tmp/does-not-exist-clamd-test.sock"):
            self.assertEqual(scan_stream(io.BytesIO(PNG))[0],"error")

    def test_legacy_file_with_prior_review_stays_quarantined_until_re_scanned(self):
        uploaded=self.submit_photo()
        key=uploaded.data["evidence"]["id"]
        self.api.force_authenticate(user=self.reviewer)
        accepted=self.api.post(f"/api/v1/control-room/evidence/{key}/review/",{
            "decision":"verified","note":"Independent review recorded against a clean fake scan.",
        },format="json")
        self.assertEqual(accepted.status_code,200)
        item=IncidentEvidence.objects.get(pk=key)
        item.scan_status="unscanned"
        item.scan_checked_at=None
        item.scan_engine=""
        item.save(update_fields=["scan_status","scan_checked_at","scan_engine"])
        download=self.api.get(f"/api/v1/control-room/evidence/{key}/download/")
        self.assertEqual(download.status_code,423)
        self.assertEqual(download.data["scan_status"],"unscanned")

    def test_backup_inventory_contains_every_file_with_original_sha256(self):
        from operations.management.commands.audit_incident_evidence import inventory
        uploaded=self.submit_photo()
        self.assertEqual(uploaded.status_code,201,uploaded.data)
        recorded=self.submit_cctv()
        self.assertEqual(recorded.status_code,201,recorded.data)
        result=inventory()
        self.assertEqual(result["schema_version"],1)
        self.assertEqual(result["file_count"],1)
        self.assertEqual(result["file_bytes"],len(PNG))
        self.assertEqual(len(result["records"]),1)
        item=result["records"][0]
        self.assertEqual(item["organisation_id"],self.org.pk)
        self.assertEqual(item["branch_id"],self.accra.pk)
        self.assertEqual(item["sha256"],IncidentEvidence.objects.get(
            pk=uploaded.data["evidence"]["id"]).sha256)
        self.assertNotIn("original_filename",item)
        output=StringIO()
        call_command("audit_incident_evidence",stdout=output)
        self.assertEqual(__import__("json").loads(output.getvalue()),result)

    def test_backup_inventory_rejects_unregistered_attachment(self):
        from operations.management.commands.audit_incident_evidence import inventory
        uploaded=self.submit_photo()
        self.assertEqual(uploaded.status_code,201,uploaded.data)
        orphan=Path(settings.IC_EVIDENCE_ROOT)/"unregistered.pdf"
        orphan.write_bytes(b"%PDF-1.7\n%%EOF")
        orphan.chmod(0o600)
        with self.assertRaisesRegex(ValueError,"unregistered"):
            inventory()
        with self.assertRaises(CommandError):
            call_command("audit_incident_evidence",stdout=StringIO())

    def test_backup_inventory_rejects_modified_evidence_bytes(self):
        from operations.management.commands.audit_incident_evidence import inventory
        result=self.submit_photo()
        self.assertEqual(result.status_code,201,result.data)
        item=IncidentEvidence.objects.get(pk=result.data["evidence"]["id"])
        file=Path(settings.IC_EVIDENCE_ROOT)/item.storage_key
        altered=bytearray(file.read_bytes())
        altered[-5]^=1
        file.write_bytes(altered)
        with self.assertRaises(Exception):
            inventory()
        with self.assertRaises(CommandError):
            call_command("audit_incident_evidence",stdout=StringIO())

    def test_backup_inventory_rejects_group_accessible_directory(self):
        from operations.management.commands.audit_incident_evidence import inventory
        result=self.submit_photo()
        self.assertEqual(result.status_code,201,result.data)
        file=Path(settings.IC_EVIDENCE_ROOT)/IncidentEvidence.objects.get(
            pk=result.data["evidence"]["id"]).storage_key
        file.parent.chmod(0o775)
        with self.assertRaisesRegex(ValueError,"Unsafe directory"):
            inventory()
        file.parent.chmod(0o700)
        self.assertEqual(inventory()["file_count"],1)

    def test_backup_inventory_rejects_symlinked_attachment(self):
        from operations.management.commands.audit_incident_evidence import inventory
        uploaded=self.submit_photo()
        self.assertEqual(uploaded.status_code,201,uploaded.data)
        item=IncidentEvidence.objects.get(pk=uploaded.data["evidence"]["id"])
        file=Path(settings.IC_EVIDENCE_ROOT)/item.storage_key
        real=file.with_suffix(".original")
        file.rename(real)
        file.symlink_to(real)
        with self.assertRaises(Exception):
            inventory()
        with self.assertRaises(CommandError):
            call_command("audit_incident_evidence",stdout=StringIO())
        file.unlink()
        real.rename(file)
        self.assertEqual(inventory()["file_count"],1)

    def test_antivirus_signature_database_accepts_fresh_daily_cvd_or_cld(self):
        from operations.control_room_evidence_scan import _signature_database_fresh
        with tempfile.TemporaryDirectory(prefix="icommand-sigtest-") as temp:
            path=Path(temp)
            db=path/"daily.cvd"
            db.write_bytes(b"X"*65536)
            with self.settings(IC_EVIDENCE_SIGNATURE_DIR=path,
                               IC_EVIDENCE_SIGNATURE_MAX_AGE_HOURS=72):
                self.assertTrue(_signature_database_fresh())
                db.rename(path/"daily.cld")
                self.assertTrue(_signature_database_fresh())
                (path/"daily.cld").unlink()
                self.assertFalse(_signature_database_fresh())

    def test_antivirus_signature_database_denies_stale_symlinked_tiny_or_invalid_age(self):
        from operations.control_room_evidence_scan import _signature_database_fresh
        import time
        with tempfile.TemporaryDirectory(prefix="icommand-sigtest-") as temp:
            folder=Path(temp)
            valid=folder/"daily.cvd"
            valid.write_bytes(b"X"*65536)
            with self.settings(IC_EVIDENCE_SIGNATURE_DIR=folder,
                               IC_EVIDENCE_SIGNATURE_MAX_AGE_HOURS=72):
                os.utime(valid,(time.time()-100*3600,time.time()-100*3600))
                self.assertFalse(_signature_database_fresh())
                os.utime(valid,None)
                self.assertTrue(_signature_database_fresh())
                valid.write_bytes(b"tiny")
                self.assertFalse(_signature_database_fresh())
                valid.unlink()
                stored=folder/"source"
                stored.write_bytes(b"X"*65536)
                valid.symlink_to(stored)
                self.assertFalse(_signature_database_fresh())
            with self.settings(IC_EVIDENCE_SIGNATURE_DIR=folder,
                               IC_EVIDENCE_SIGNATURE_MAX_AGE_HOURS=-1):
                self.assertFalse(_signature_database_fresh())

    def test_scanner_health_command_denies_unavailable_configuration(self):
        with self.settings(IC_EVIDENCE_CLAMD_SOCKET=""):
            with self.assertRaises(CommandError):
                call_command("check_incident_evidence_scanner",stdout=StringIO())

    def test_real_client_file_intake_requires_independent_offsite_approval(self):
        # This non-demo tenant has a fake clean scanner; the independent
        # real-client upload gate must still fail closed.
        with self.settings(IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS=False):
            blocked=self.submit_photo()
            self.assertEqual(blocked.status_code,503,blocked.data)
            self.assertEqual(IncidentEvidence.objects.count(),0)
            self.assertFalse(list(Path(settings.IC_EVIDENCE_ROOT).rglob("*.png")))
            cctv=self.submit_cctv()
            self.assertEqual(cctv.status_code,201,cctv.data)
            self.assertFalse(cctv.data["evidence"]["has_attachment"])

    def test_real_client_file_intake_also_requires_scanner_when_approved(self):
        with self.settings(IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS=True,
                           IC_EVIDENCE_CLAMD_SOCKET=""):
            blocked=self.submit_photo()
            self.assertEqual(blocked.status_code,503,blocked.data)
            self.assertEqual(IncidentEvidence.objects.count(),0)

    def test_head_office_retention_review_queue_tracks_due_upcoming_and_holds(self):
        from datetime import timedelta
        day=timezone.localdate()
        ids=[self.submit_cctv().data["evidence"]["id"] for _ in range(5)]
        IncidentEvidence.objects.filter(pk=ids[0]).update(
            retention_review_on=day-timedelta(days=3)
        )
        IncidentEvidence.objects.filter(pk=ids[1]).update(
            retention_review_on=day
        )
        IncidentEvidence.objects.filter(pk=ids[2]).update(
            retention_review_on=day+timedelta(days=12)
        )
        IncidentEvidence.objects.filter(pk=ids[3]).update(
            retention_review_on=day+timedelta(days=60)
        )
        IncidentEvidence.objects.filter(pk=ids[4]).update(
            legal_hold=True, legal_hold_by=self.reviewer,
            legal_hold_at=timezone.now(),
            legal_hold_reason="Keep this synthetic CCTV reference under active hold."
        )
        IncidentEvidence.objects.filter(pk=ids[0]).update(
            legal_hold=True, legal_hold_by=self.reviewer,
            legal_hold_at=timezone.now(),
            legal_hold_reason="Preserve past-due synthetic incident evidence."
        )
        self.api.force_authenticate(user=self.reviewer)
        url=f"/api/v1/control-room/evidence/retention-reviews/?organisation={self.org.pk}"
        due=self.api.get(url)
        self.assertEqual(due.status_code,200,due.data)
        self.assertEqual(due.data["counts"],{
            "due":2,"next30":1,"held":2,"held_without_date":1
        })
        self.assertEqual(due.data["total"],2)
        by_id={row["id"]:row for row in due.data["results"]}
        self.assertEqual(by_id[ids[0]]["state"],"overdue")
        self.assertEqual(by_id[ids[0]]["days_until_review"],-3)
        self.assertTrue(by_id[ids[0]]["legal_hold"])
        self.assertEqual(by_id[ids[1]]["state"],"due_today")
        self.assertEqual(self.api.get(url+"&view=next30").data["results"][0]["id"],ids[2])
        held=self.api.get(url+"&view=held").data["results"]
        self.assertEqual({x["id"] for x in held},{ids[0],ids[4]})
        self.assertEqual(next(x for x in held if x["id"]==ids[4])["state"],"hold_without_date")
        all_items=self.api.get(url+"&view=all").data["results"]
        self.assertEqual({x["id"] for x in all_items},set(ids))
        self.assertEqual(due["Cache-Control"],"private, no-store, max-age=0")

    def test_review_queue_hides_private_file_and_has_no_mutating_side_effects(self):
        from datetime import timedelta
        uploaded=self.submit_photo()
        self.assertEqual(uploaded.status_code,201,uploaded.data)
        row=IncidentEvidence.objects.get(pk=uploaded.data["evidence"]["id"])
        location=Path(settings.IC_EVIDENCE_ROOT)/row.storage_key
        IncidentEvidence.objects.filter(pk=row.pk).update(
            retention_review_on=timezone.localdate()-timedelta(days=1)
        )
        prior_audits=AuditEvent.objects.count()
        self.api.force_authenticate(user=self.reviewer)
        url=f"/api/v1/control-room/evidence/retention-reviews/?organisation={self.org.pk}"
        response=self.api.get(url)
        self.assertEqual(response.status_code,200)
        entry=response.data["results"][0]
        self.assertEqual(entry["id"],row.pk)
        self.assertEqual(entry["reference"],self.incident.reference)
        for secret in ("storage_key","sha256","description","source_reference",
                       "source_camera","original_filename","legal_hold_reason"):
            self.assertNotIn(secret,entry)
        self.assertNotIn(row.storage_key,str(response.data))
        self.assertTrue(location.is_file())
        self.assertEqual(location.read_bytes(),PNG)
        self.assertEqual(AuditEvent.objects.count(),prior_audits)
        self.assertIsNone(IncidentEvidence.objects.get(pk=row.pk).legal_hold_at)

    def test_retention_queue_is_head_office_only_and_branch_scoped(self):
        from datetime import timedelta
        reference=self.submit_cctv()
        self.assertEqual(reference.status_code,201)
        IncidentEvidence.objects.filter(pk=reference.data["evidence"]["id"]).update(
            retention_review_on=timezone.localdate()+timedelta(days=2)
        )
        url=f"/api/v1/control-room/evidence/retention-reviews/?organisation={self.org.pk}&view=all"
        for user in (self.manager,self.sibling,self.guard,self.foreign):
            self.api.force_authenticate(user=user)
            self.assertEqual(self.api.get(url).status_code,403)
        self.api.force_authenticate(user=None)
        self.assertIn(self.api.get(url).status_code,(401,403))
        self.api.force_authenticate(user=self.reviewer)
        own=self.api.get(url)
        self.assertEqual(own.status_code,200,own.data)
        self.assertEqual(own.data["total"],1)
        sibling=self.api.get(url+f"&branch={self.takoradi.pk}")
        self.assertEqual(sibling.status_code,200)
        self.assertEqual(sibling.data["total"],0)
        foreign_branch=Branch.objects.create(
            organisation=self.other_org,name="Outside branch",code="OUT"
        )
        self.assertEqual(self.api.get(url+f"&branch={foreign_branch.pk}").status_code,400)
        self.assertEqual(self.api.get(
            f"/api/v1/control-room/evidence/retention-reviews/?organisation={self.other_org.pk}&view=all"
        ).status_code,403)
        self.reviewer.is_active=False
        self.reviewer.save(update_fields=["is_active"])
        self.assertEqual(self.api.get(url).status_code,403)
        self.reviewer.is_active=True
        self.reviewer.save(update_fields=["is_active"])
        AccessGrant.objects.filter(user=self.reviewer).delete()
        self.assertEqual(self.api.get(url).status_code,403)

    def test_retention_review_queue_filters_are_validated_and_pages_are_bounded(self):
        url=f"/api/v1/control-room/evidence/retention-reviews/?organisation={self.org.pk}"
        self.api.force_authenticate(user=self.reviewer)
        for suffix in ("&view=private","&page=0","&page=10001","&page=n/a",
                       "&branch=0","&branch=not-a-number"):
            self.assertEqual(self.api.get(url+suffix).status_code,400,suffix)
        self.assertEqual(self.api.get(
            "/api/v1/control-room/evidence/retention-reviews/?view=due"
        ).status_code,400)
        from datetime import timedelta
        sample=IncidentEvidence(
            case_id=self.case_id,kind="cctv_reference",title="Fictional audit fixture",
            description="Generated metadata-only custody test reference",
            source_camera="CAM-1",source_reference="LOCAL-CLIP-1",
            recorded_at=timezone.now(),submitted_by=self.manager,
            scan_status="not_applicable",
            retention_review_on=timezone.localdate()-timedelta(days=1),
        )
        IncidentEvidence.objects.bulk_create([
            IncidentEvidence(
                case_id=sample.case_id,kind=sample.kind,title=sample.title,
                description=sample.description,source_camera=sample.source_camera,
                source_reference=sample.source_reference,recorded_at=sample.recorded_at,
                submitted_by=sample.submitted_by,scan_status=sample.scan_status,
                retention_review_on=sample.retention_review_on,
            ) for _ in range(52)
        ])
        first=self.api.get(url).data
        self.assertEqual(first["total"],52)
        self.assertEqual(len(first["results"]),50)
        self.assertEqual(first["next_page"],2)
        second=self.api.get(url+"&page=2").data
        self.assertEqual(len(second["results"]),2)
        self.assertIsNone(second["next_page"])
        self.assertFalse(
            {x["id"] for x in first["results"]}&{x["id"] for x in second["results"]}
        )

    def test_manual_retention_review_preserves_file_hold_and_audit_history(self):
        from datetime import timedelta
        original=self.submit_photo()
        self.assertEqual(original.status_code,201,original.data)
        evidence_id=original.data["evidence"]["id"]
        item=IncidentEvidence.objects.get(pk=evidence_id)
        original_file=Path(settings.IC_EVIDENCE_ROOT)/item.storage_key
        old_due=timezone.localdate()-timedelta(days=2)
        next_due=timezone.localdate()+timedelta(days=180)
        IncidentEvidence.objects.filter(pk=evidence_id).update(
            legal_hold=True,legal_hold_by=self.reviewer,
            legal_hold_at=timezone.now(),
            legal_hold_reason="Preserve original evidence during the legal hold.",
            retention_review_on=old_due,
        )
        self.api.force_authenticate(user=self.reviewer)
        url=f"/api/v1/control-room/evidence/{evidence_id}/custody/"
        res=self.api.post(url,{
            "action":"record_retention_review","review_on":next_due.isoformat(),
            "note":"Inspected custody metadata and retained evidence under the active legal hold."
        },format="json")
        self.assertEqual(res.status_code,200,res.data)
        self.assertEqual(res.data["evidence"]["retention_review_on"],next_due.isoformat())
        self.assertEqual(res.data["evidence"]["retention_last_reviewed_by"],self.reviewer.username)
        self.assertEqual(res.data["evidence"]["retention_last_review_note"],
            "Inspected custody metadata and retained evidence under the active legal hold.")
        self.assertTrue(res.data["evidence"]["retention_last_reviewed_at"])
        self.assertTrue(res.data["evidence"]["legal_hold"])
        self.assertIn("Inspected custody metadata",res.data["evidence"]["retention_last_review_note"])
        self.api.force_authenticate(user=self.manager)
        branch_view=self.api.get(self.path)
        self.assertEqual(branch_view.status_code,200,branch_view.data)
        self.assertEqual(branch_view.data["results"][0]["retention_last_review_note"],"")
        self.assertEqual(branch_view.data["results"][0]["legal_hold_reason"],"")
        self.assertTrue(branch_view.data["results"][0]["legal_hold"])
        self.api.force_authenticate(user=self.reviewer)
        hq_view=self.api.get(self.path)
        self.assertEqual(hq_view.status_code,200,hq_view.data)
        self.assertIn("Inspected custody metadata",hq_view.data["results"][0]["retention_last_review_note"])
        item.refresh_from_db()
        self.assertTrue(item.legal_hold)
        self.assertEqual(item.legal_hold_reason,"Preserve original evidence during the legal hold.")
        self.assertTrue(original_file.is_file())
        self.assertEqual(original_file.read_bytes(),PNG)
        audit=AuditEvent.objects.get(
            action="control_room_evidence_custody",resource_id=str(evidence_id)
        )
        self.assertEqual(audit.changes["action"],"record_retention_review")
        self.assertFalse(audit.changes["automatic_deletion"])
        self.assertTrue(audit.changes["preserved_legal_hold"])
        self.assertEqual(audit.changes["previous"]["retention_review_on"],old_due.isoformat())
        self.assertEqual(audit.changes["new_review_on"],next_due.isoformat())
        duplicate=self.api.post(url,{
            "action":"record_retention_review",
            "review_on":(next_due+timedelta(days=1)).isoformat(),
            "note":"A second review on the same day should never replace this decision."
        },format="json")
        self.assertEqual(duplicate.status_code,409)
        self.assertEqual(AuditEvent.objects.filter(
            action="control_room_evidence_custody",resource_id=str(evidence_id)
        ).count(),1)
        listing=self.api.get(
            f"/api/v1/control-room/evidence/retention-reviews/?organisation={self.org.pk}&view=all"
        )
        self.assertEqual(listing.status_code,200,listing.data)
        self.assertEqual(listing.data["results"][0]["last_reviewed_at"],
                         res.data["evidence"]["retention_last_reviewed_at"])
        self.assertNotIn("retention_last_review_note",listing.data["results"][0])
        self.assertNotIn("Inspected custody metadata",str(listing.data))

    def test_manual_retention_review_enforces_required_date_and_role_permissions(self):
        from datetime import timedelta
        evidence=self.submit_cctv()
        evidence_id=evidence.data["evidence"]["id"]
        url=f"/api/v1/control-room/evidence/{evidence_id}/custody/"
        payload={
            "action":"record_retention_review",
            "note":"Retain the original reference and set the next custody review.",
            "review_on":(timezone.localdate()+timedelta(days=45)).isoformat(),
        }
        for account in (self.manager,self.guard,self.sibling,self.foreign):
            self.api.force_authenticate(user=account)
            self.assertEqual(self.api.post(url,payload,format="json").status_code,404)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.api.post(url,payload,format="json").status_code,409)
        IncidentEvidence.objects.filter(pk=evidence_id).update(
            retention_review_on=timezone.localdate()
        )
        for invalid in (None,"2020-01-01","not-a-date",
                        (timezone.localdate()+timedelta(days=3651)).isoformat()):
            res=self.api.post(url,{**payload,"review_on":invalid},format="json")
            self.assertEqual(res.status_code,400,res.data)
        self.assertEqual(self.api.post(url,{
            **payload,"note":"too short",
        },format="json").status_code,400)
        self.reviewer.is_active=False
        self.reviewer.save(update_fields=["is_active"])
        self.assertEqual(self.api.post(url,payload,format="json").status_code,403)
        self.reviewer.is_active=True
        self.reviewer.save(update_fields=["is_active"])
        AccessGrant.objects.filter(user=self.reviewer).delete()
        self.assertEqual(self.api.post(url,payload,format="json").status_code,404)
        item=IncidentEvidence.objects.get(pk=evidence_id)
        self.assertIsNone(item.retention_last_reviewed_at)
        self.assertIsNone(item.retention_last_reviewed_by)
        self.assertFalse(AuditEvent.objects.filter(
            action="control_room_evidence_custody",resource_id=str(evidence_id)
        ).exists())

    def test_custody_review_requires_an_independent_head_office_reviewer(self):
        from datetime import timedelta
        self.api.force_authenticate(user=self.reviewer)
        reference=self.submit_cctv()
        self.assertEqual(reference.status_code,201,reference.data)
        id_=reference.data["evidence"]["id"]
        IncidentEvidence.objects.filter(pk=id_).update(retention_review_on=timezone.localdate())
        payload={
            "action":"record_retention_review",
            "review_on":(timezone.localdate()+timedelta(days=90)).isoformat(),
            "note":"Independent Head Office custodian inspected the reference and preserved it.",
        }
        endpoint=f"/api/v1/control-room/evidence/{id_}/custody/"
        self.assertEqual(self.api.post(endpoint,payload,format="json").status_code,403)
        second=get_user_model().objects.create_user("another-hq-retention-reviewer",password="testing-only")
        AccessGrant.objects.create(user=second,organisation=self.org,role="admin")
        self.api.force_authenticate(user=second)
        self.assertEqual(self.api.post(endpoint,payload,format="json").status_code,200)
        self.assertEqual(IncidentEvidence.objects.get(pk=id_).retention_last_reviewed_by_id,second.pk)

    def test_manual_retention_review_failure_rolls_back_date_and_actor(self):
        from datetime import timedelta
        reference=self.submit_cctv()
        id_=reference.data["evidence"]["id"]
        prior=timezone.localdate()-timedelta(days=1)
        IncidentEvidence.objects.filter(pk=id_).update(retention_review_on=prior)
        self.api.force_authenticate(user=self.reviewer)
        action={
            "action":"record_retention_review",
            "review_on":(timezone.localdate()+timedelta(days=60)).isoformat(),
            "note":"Review has to be atomic with its independently preserved audit record.",
        }
        with patch("operations.control_room_evidence_custody_views.AuditEvent.objects.create",
                   side_effect=RuntimeError("synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.api.post(f"/api/v1/control-room/evidence/{id_}/custody/",
                              action,format="json")
        row=IncidentEvidence.objects.get(pk=id_)
        self.assertEqual(row.retention_review_on,prior)
        self.assertIsNone(row.retention_last_reviewed_at)
        self.assertIsNone(row.retention_last_reviewed_by_id)
        self.assertEqual(row.retention_last_review_note,"")
