"""Independent approval of quarantine recovery and replacement, without rewriting history."""
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated

from .models import AuditEvent, Employee, EquipmentRecovery as Recovery, EquipmentReconciliation as Transfer, SiteEquipment as Item
from .equipment_custody_views import reply, _scope, _item, _body, _audit, PENDING, USABLE
from .shift_handover_views import _txt
from .branch_access import management_scopes
from .equipment_custody_views import ROLES


def _items(user):
    if not user.is_active:
        return Item.objects.none()
    orgs, branches = management_scopes(user, ROLES)
    return Item.objects.filter(Q(organisation_id__in=orgs) | Q(branch_id__in=branches),
        branch__organisation_id=F("organisation_id"), site__organisation_id=F("organisation_id"),
        site__branch_id=F("branch_id"), custodian__organisation_id=F("organisation_id"))


def _active(item):
    return item.branch.status == "active" and item.site.status == "active"


def _manager(item, user):
    return _scope(user, item.organisation_id, item.branch_id) and user.pk != item.custodian.user_id


def _row(r, user, item):
    return {"id": r.pk, "kind": r.kind, "state": r.state, "note": r.note,
        "expected_condition": r.expected_condition, "resulting_condition": r.resulting_condition,
        "replacement_tag": r.replacement_tag, "replacement_id": r.replacement_id,
        "requested_at": r.requested_at.isoformat(), "review_note": r.review_note,
        "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
        "requested_by": r.requested_by.get_username(),
        "reviewed_by": r.reviewed_by.get_username() if r.reviewed_by_id else None,
        "can_review": r.state == "pending" and _manager(item, user) and user.pk != r.requested_by_id}


def _pending_transfer(item):
    return Transfer.objects.filter(equipment=item, state__in=PENDING).exists()


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def history(request, item_id):
    item = _items(request.user).select_related("custodian", "site").filter(pk=item_id).first()
    if item is None:
        return reply({"detail": "Equipment not found."}, 404)
    transfers = Transfer.objects.filter(equipment=item, handover__organisation_id=item.organisation_id,
        handover__branch_id=item.branch_id, handover__site_id=item.site_id)
    recoveries = Recovery.objects.filter(equipment=item)
    # Baseline and replacement registration events are retained separately from transfer reports.
    baseline = AuditEvent.objects.filter(organisation_id=item.organisation_id, resource="SiteEquipment",
        resource_id=str(item.pk), action__in=["equipment_registered", "equipment_replacement_registered"]
    ).order_by("occurred_at", "pk").values("occurred_at", "action", "changes")[:10]
    raw = request.query_params.get("page", "1")
    if not raw.isascii() or not raw.isdecimal() or len(raw)>6 or int(raw)<1:
        raise ValidationError({"page": "Invalid page."})
    page = int(raw)
    start, end = (page-1)*25, page*25
    return reply({"item": _item(item), "page": page, "page_size": 25,
        "baseline": list(baseline), "transfer_total": transfers.count(), "recovery_total": recoveries.count(),
        "transfers": [{"id": r.pk, "handover": r.handover_id, "state": r.state,
            "from_holder": r.from_holder.full_name, "to_holder": r.to_holder.full_name,
            "expected_condition": r.expected_condition, "declared_condition": r.declared_condition,
            "observed_condition": r.observed_condition, "request_note": r.request_note,
            "receiver_note": r.receiver_note, "review_note": r.review_note,
            "requested_at": r.requested_at.isoformat(),
            "received_at": r.received_at.isoformat() if r.received_at else None,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None}
            for r in transfers.select_related("from_holder", "to_holder")[start:end]],
        "recoveries": [_row(r, request.user, item) for r in recoveries.select_related("requested_by", "reviewed_by")[start:end]]})


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def recoveries(request, item_id):
    user = request.user
    with transaction.atomic():
        item = _items(user).select_for_update(of=("self",)).filter(pk=item_id).first()
        if item is None:
            return reply({"detail": "Equipment not found."}, 404)
        qs = Recovery.objects.filter(equipment=item)
        pending = qs.filter(state="pending").exists()
        can_request = _manager(item, user) and _active(item) and item.quarantined and not item.retired and not pending and not _pending_transfer(item)
        if request.method == "GET":
            return reply({"item": _item(item), "can_request": can_request,
                "results": [_row(r, user, item) for r in qs.select_related("requested_by", "reviewed_by")[:25]],
                "total": qs.count()})
        if not can_request:
            return reply({"detail": "Equipment is not eligible for a recovery request."}, 409)
        data = _body(request)
        kind = data.get("kind")
        if kind not in Recovery.Kind.values:
            raise ValidationError({"kind": "Choose repaired, recovered or replaced."})
        condition = data.get("condition")
        if condition not in USABLE:
            raise ValidationError({"condition": "Recovery requires a reported usable condition."})
        note = _txt(data.get("note"), "note", minimum=10, maximum=700)
        tag, name = "", ""
        if kind == "replaced":
            tag = _txt(data.get("replacement_tag"), "replacement_tag", minimum=2, maximum=60).upper()
            name = _txt(data.get("replacement_name"), "replacement_name", minimum=2, maximum=100)
            if len(tag)>60 or Item.objects.filter(organisation_id=item.organisation_id, tag=tag).exists():
                return reply({"detail": "Choose a new unused equipment tag."}, 409)
        r = Recovery.objects.create(equipment=item, kind=kind, expected_revision=item.revision,
            expected_condition=item.condition, expected_holder_id=item.custodian_id,
            resulting_condition=condition, replacement_tag=tag, replacement_name=name,
            requested_by=user, note=note)
        _audit(user, item.organisation_id, "EquipmentRecovery", r.pk, "equipment_recovery_requested",
            {"equipment_id": item.pk, "branch_id": item.branch_id, "kind": kind,
             "expected_revision": item.revision, "note": note})
        return reply(_row(r, user, item), 201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review(request, recovery_id):
    data = _body(request)
    action = data.get("action")
    if action not in ("approve", "reject"):
        raise ValidationError({"action": "Choose approve or reject."})
    note = _txt(data.get("note"), "note", minimum=10, maximum=700)
    user = request.user
    with transaction.atomic():
        item_id = Recovery.objects.filter(pk=recovery_id).values_list("equipment_id", flat=True).first()
        item = _items(user).select_for_update(of=("self",)).filter(pk=item_id).first()
        if item is None:
            return reply({"detail": "Recovery not found."}, 404)
        r = Recovery.objects.select_for_update().get(pk=recovery_id, equipment=item)
        if not _manager(item, user) or user.pk == r.requested_by_id:
            return reply({"detail": "A different authorized manager must review."}, 403)
        if r.state != "pending":
            return reply({"detail": "Recovery already reviewed."}, 409)
        if action == "approve":
            if (not _active(item) or not item.quarantined or item.retired or _pending_transfer(item)
                    or item.revision != r.expected_revision or item.condition != r.expected_condition
                    or item.custodian_id != r.expected_holder_id or r.resulting_condition not in USABLE):
                return reply({"detail": "Inventory changed or is not eligible. Reject and investigate."}, 409)
            from .models import AccessGrant
            holder = item.custodian
            if (holder.status != Employee.Status.ACTIVE or holder.branch_id != item.branch_id
                    or holder.role != "guard" or not AccessGrant.objects.filter(
                        user_id=holder.user_id, user__is_active=True, organisation_id=item.organisation_id,
                        branch_id=item.branch_id, role="guard", region__isnull=True, client__isnull=True,
                        site__isnull=True).exists()):
                return reply({"detail": "Current recorded custodian is not eligible. Investigate before recovery."}, 409)
            if r.kind == "replaced":
                try:
                    with transaction.atomic():
                        replacement = Item.objects.create(organisation_id=item.organisation_id, branch_id=item.branch_id,
                            site_id=item.site_id, tag=r.replacement_tag, name=r.replacement_name,
                            condition=r.resulting_condition, custodian_id=item.custodian_id, registered_by=user)
                except IntegrityError:
                    return reply({"detail": "Replacement tag is now in use. Reject and submit a new request."}, 409)
                r.replacement = replacement
                item.retired = True
                _audit(user, item.organisation_id, "SiteEquipment", replacement.pk, "equipment_replacement_registered",
                    {"previous_equipment_id": item.pk, "recovery_id": r.pk, "branch_id": item.branch_id,
                     "tag": replacement.tag, "custodian_id": replacement.custodian_id,
                     "condition": replacement.condition, "manual_baseline": True})
            else:
                item.condition = r.resulting_condition
                item.quarantined = False
            item.revision += 1
            item.save(update_fields=["condition", "quarantined", "retired", "revision"])
            r.state = "approved"
        else:
            r.state = "rejected"
        r.reviewed_by = user
        r.reviewed_at = timezone.now()
        r.review_note = note
        r.save(update_fields=["state", "replacement", "reviewed_by", "reviewed_at", "review_note"])
        _audit(user, item.organisation_id, "EquipmentRecovery", r.pk, "equipment_recovery_"+action,
            {"equipment_id": item.pk, "branch_id": item.branch_id, "replacement_id": r.replacement_id,
             "revision": item.revision, "note": note, "manual_report_only": True})
        return reply(_row(r, user, item))
