"""Scoped equipment register and three-party reconciliation; declarations are not physical proof."""
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes
from .models import AuditEvent, Employee, EquipmentReconciliation as Record, ShiftHandover, Site, SiteEquipment as Item
from .shift_handover_views import _guard_grant, _id, _txt, _visible

ROLES = {"admin", "executive", "operations", "supervisor"}
PENDING = ("pending_receiver", "pending_review")
USABLE = ("good", "worn")


def reply(data, status=200):
    r = Response(data, status=status)
    r["Cache-Control"] = "private, no-store"
    return r


def _scope(user, org, branch):
    if not user.is_active:
        return False
    orgs, branches = management_scopes(user, ROLES)
    return org in orgs or branch in branches


def _item_scope(item, h):
    return (item.organisation_id == h.organisation_id and item.branch_id == h.branch_id
            and item.site_id == h.site_id)


def _active(h):
    return (h.branch.status == "active" and h.site.status == "active"
            and h.branch.organisation_id == h.organisation_id
            and h.site.organisation_id == h.organisation_id and h.site.branch_id == h.branch_id)


def _pair_current(h):
    for assignment in (h.outgoing, h.incoming):
        employee = assignment.employee
        if (not employee.user_id or not _guard_grant(employee.user, assignment)
                or assignment.shift.site_id != h.site_id
                or assignment.shift.branch_id != h.branch_id
                or assignment.shift.organisation_id != h.organisation_id):
            return False
    return h.outgoing.employee_id != h.incoming.employee_id


def _condition(value):
    if value not in Item.Condition.values:
        raise ValidationError({"condition": "Choose good, worn, faulty or missing."})
    return value


def _audit(user, org, resource, pk, action, changes):
    AuditEvent.objects.create(actor=user, organisation_id=org, resource=resource,
        resource_id=str(pk), action=action, changes=changes)


def _item(i):
    return {"id": i.pk, "tag": i.tag, "name": i.name, "site": i.site_id,
            "site_name": i.site.name, "condition": i.condition,
            "custodian": i.custodian_id, "custodian_name": i.custodian.full_name, "revision": i.revision, "quarantined": i.quarantined, "retired": i.retired}


def _independent(user, r, h):
    return (_scope(user, h.organisation_id, h.branch_id)
            and user.pk not in (r.requested_by_id, r.received_by_id, h.initiated_by_id,
                                h.outgoing.employee.user_id, h.incoming.employee.user_id))


def _record(r, user, h):
    return {"id": r.pk, "equipment": r.equipment_id, "tag": r.equipment.tag, "name": r.equipment.name,
            "state": r.state, "expected_condition": r.expected_condition,
            "declared_condition": r.declared_condition, "observed_condition": r.observed_condition,
            "request_note": r.request_note, "receiver_note": r.receiver_note, "review_note": r.review_note,
            "from_holder": r.from_holder_id, "to_holder": r.to_holder_id,
            "requested_at": r.requested_at.isoformat(),
            "received_at": r.received_at.isoformat() if r.received_at else None,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            "can_receive": r.state == "pending_receiver" and _guard_grant(user, h.incoming) and h.status != "rejected",
            "can_review": r.state in PENDING and _independent(user, r, h)}


def _body(request):
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Submit a JSON object."})
    return request.data


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def register(request):
    user = request.user
    if not user.is_active:
        return reply({"detail": "Equipment register not found."}, 404)
    orgs, branches = management_scopes(user, ROLES)
    if request.method == "GET":
        qs = Item.objects.filter(Q(organisation_id__in=orgs) | Q(branch_id__in=branches),
            branch__organisation_id=F("organisation_id"), site__branch_id=F("branch_id"),
            site__organisation_id=F("organisation_id"), custodian__organisation_id=F("organisation_id"))
        sites = Site.objects.filter(Q(organisation_id__in=orgs) | Q(branch_id__in=branches),
            status="active", branch__status="active", branch__organisation_id=F("organisation_id"))
        guards = Employee.objects.filter(Q(organisation_id__in=orgs) | Q(branch_id__in=branches),
            role="guard", status="active", user__is_active=True, branch__status="active",
            branch__organisation_id=F("organisation_id"))
        for param in ("organisation", "branch"):
            value = request.query_params.get(param)
            if value is not None:
                if not value.isascii() or not value.isdecimal() or len(value)>18 or int(value)<1:
                    raise ValidationError({param: "Invalid identifier."})
                filters = {param+"_id": int(value)}
                qs, sites, guards = qs.filter(**filters), sites.filter(**filters), guards.filter(**filters)
        search = request.query_params.get("q", "").strip()
        if len(search)>100:
            raise ValidationError({"q": "Search must be at most 100 characters."})
        if search:
            qs = qs.filter(Q(tag__icontains=search) | Q(name__icontains=search)
                | Q(site__name__icontains=search) | Q(custodian__first_name__icontains=search)
                | Q(custodian__last_name__icontains=search))
        state = request.query_params.get("state", "all")
        if state == "active":
            qs = qs.filter(quarantined=False, retired=False)
        elif state == "quarantined":
            qs = qs.filter(quarantined=True, retired=False)
        elif state == "retired":
            qs = qs.filter(retired=True)
        elif state != "all":
            raise ValidationError({"state": "Unknown inventory filter."})
        raw_page = request.query_params.get("page", "1")
        if not raw_page.isascii() or not raw_page.isdecimal() or len(raw_page)>6 or int(raw_page)<1:
            raise ValidationError({"page": "Invalid page."})
        page = int(raw_page)
        total = qs.count()
        return reply({"results": [_item(i) for i in qs.select_related("site", "custodian")[(page-1)*25:page*25]],
                      "total": total, "page": page, "page_size": 25, "can_register": bool(orgs or branches),
                      "sites": list(sites.values("id", "name", "branch_id").order_by("name")[:200]),
                      "guards": [{"id": e.pk, "name": e.full_name, "branch_id": e.branch_id}
                                 for e in guards.order_by("first_name","pk")[:300]]})
    data = _body(request)
    site_id, holder_id = _id(data.get("site"), "site"), _id(data.get("custodian"), "custodian")
    tag = _txt(data.get("tag"), "tag", minimum=2, maximum=60).upper()
    if len(tag)>60:
        raise ValidationError({"tag": "Tag exceeds 60 characters."})
    name = _txt(data.get("name"), "name", minimum=2, maximum=100)
    note = _txt(data.get("note"), "note", minimum=10, maximum=700)
    condition = _condition(data.get("condition"))
    with transaction.atomic():
        site = Site.objects.filter(pk=site_id, status="active", branch__status="active",
                                  branch__organisation_id=F("organisation_id")).first()
        if site is None or not _scope(user, site.organisation_id, site.branch_id):
            return reply({"detail": "Site not found."}, 404)
        # Transfer approval and new custody share the same employee lock.
        holder = Employee.objects.select_for_update(of=("self",)).filter(pk=holder_id, organisation_id=site.organisation_id,
            branch_id=site.branch_id, role="guard", status="active", user__is_active=True).first()
        if not _scope(user,site.organisation_id,site.branch_id):
            return reply({"detail":"Site not found."},404)
        if holder is None:
            raise ValidationError({"custodian": "Select an active officer from this branch."})
        from .models import AccessGrant
        if not AccessGrant.objects.filter(user_id=holder.user_id, organisation_id=site.organisation_id,
            branch_id=site.branch_id, role="guard", region__isnull=True, site__isnull=True, client__isnull=True).exists():
            raise ValidationError({"custodian": "Current branch guard grant required."})
        try:
            with transaction.atomic():
                item = Item.objects.create(organisation_id=site.organisation_id, branch_id=site.branch_id,
                    site=site, tag=tag, name=name, condition=condition, custodian=holder, registered_by=user, quarantined=condition not in USABLE)
        except IntegrityError:
            return reply({"detail": "Equipment tag already registered in this company."}, 409)
        _audit(user, item.organisation_id, "SiteEquipment", item.pk, "equipment_registered",
               {"tag": tag, "site_id": site.pk, "branch_id": site.branch_id, "custodian_id": holder.pk,
                "condition": condition, "note": note, "manual_baseline": True})
        return reply(_item(item), 201)


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def reconciliations(request, handover_id):
    user = request.user
    if not user.is_active:
        return reply({"detail": "Handover not found."}, 404)
    with transaction.atomic():
        h = ShiftHandover.objects.select_for_update().filter(pk=handover_id).first()
        if h is None or not _visible(user).filter(pk=handover_id).exists():
            return reply({"detail": "Handover not found."}, 404)
        if not (_scope(user, h.organisation_id, h.branch_id) or _guard_grant(user, h.outgoing)
                or _guard_grant(user, h.incoming)):
            return reply({"detail": "Equipment reconciliation not found."}, 404)
        records = Record.objects.filter(handover=h, equipment__organisation_id=h.organisation_id,
            equipment__branch_id=h.branch_id, equipment__site_id=h.site_id).select_related("equipment")
        may_request = (_active(h) and h.status in ("pending_receiver", "pending_supervisor")
                       and _pair_current(h) and _guard_grant(user, h.outgoing))
        if request.method == "GET":
            eligible = Item.objects.filter(organisation_id=h.organisation_id, branch_id=h.branch_id,
                site_id=h.site_id, custodian_id=h.outgoing.employee_id, condition__in=USABLE, quarantined=False, retired=False
            ).exclude(pk__in=Record.objects.filter(state__in=PENDING).values("equipment_id")
            ).exclude(pk__in=records.values("equipment_id"))
            return reply({"results": [_record(r, user, h) for r in records],
                "candidates": [_item(i) for i in eligible.select_related("site","custodian")[:100]] if may_request else []})
        if not may_request:
            return reply({"detail": "Only the current outgoing officer can propose an eligible equipment transfer."}, 403)
        data = _body(request)
        item_id = _id(data.get("equipment"), "equipment")
        condition = _condition(data.get("condition"))
        note = _txt(data.get("note"), "note", minimum=10, maximum=700)
        item = Item.objects.select_for_update().filter(pk=item_id, organisation_id=h.organisation_id,
            branch_id=h.branch_id, site_id=h.site_id).first()
        if item is None:
            return reply({"detail": "Equipment not found."}, 404)
        if item.custodian_id != h.outgoing.employee_id or item.condition not in USABLE or item.quarantined or item.retired:
            return reply({"detail": "Equipment is not currently transferable by this officer."}, 409)
        try:
            with transaction.atomic():
                r = Record.objects.create(handover=h, equipment=item, from_holder_id=h.outgoing.employee_id,
                    to_holder_id=h.incoming.employee_id, expected_revision=item.revision,
                    expected_condition=item.condition, declared_condition=condition, requested_by=user, request_note=note)
        except IntegrityError:
            return reply({"detail": "Equipment already has a reconciliation for this handover or another pending transfer."}, 409)
        _audit(user, h.organisation_id, "EquipmentReconciliation", r.pk, "equipment_transfer_requested",
               {"handover_id": h.pk, "equipment_id": item.pk, "branch_id": h.branch_id,
                "from_holder": r.from_holder_id, "to_holder": r.to_holder_id, "expected_revision": item.revision,
                "declared_condition": condition, "note": note})
        return reply(_record(r, user, h), 201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def reconcile_action(request, record_id):
    data = _body(request)
    action = data.get("action")
    if action not in ("receive", "approve", "reject"):
        raise ValidationError({"action": "Choose receive, approve or reject."})
    note = _txt(data.get("note"), "note", minimum=10, maximum=700)
    user = request.user
    with transaction.atomic():
        h_id = Record.objects.filter(pk=record_id).values_list("handover_id", flat=True).first()
        if h_id is None or not user.is_active:
            return reply({"detail": "Reconciliation not found."}, 404)
        h = ShiftHandover.objects.select_for_update().get(pk=h_id)
        if not _visible(user).filter(pk=h.pk).exists():
            return reply({"detail": "Reconciliation not found."}, 404)
        r = Record.objects.select_for_update().get(pk=record_id)
        item = Item.objects.select_for_update().get(pk=r.equipment_id)
        if not _item_scope(item, h):
            return reply({"detail": "Reconciliation not found."}, 404)
        if action == "receive":
            if not _guard_grant(user, h.incoming):
                return reply({"detail": "Incoming officer required."}, 403)
            if r.state != "pending_receiver" or h.status == "rejected" or not _active(h) or not _pair_current(h):
                return reply({"detail": "Reconciliation is no longer eligible for incoming report."}, 409)
            r.observed_condition = _condition(data.get("condition"))
            r.received_by = user
            r.received_at = timezone.now()
            r.receiver_note = note
            r.state = "pending_review"
            r.save(update_fields=["observed_condition","received_by","received_at","receiver_note","state"])
        else:
            if not _independent(user, r, h):
                return reply({"detail": "Independent branch manager required."}, 403)
            if r.state not in PENDING:
                return reply({"detail": "Reconciliation already finalized."}, 409)
            if action == "approve":
                if (r.state != "pending_review" or h.status not in ("approved", "rejected") or not _active(h)
                        or not _pair_current(h) or r.received_by_id != h.incoming.employee.user_id
                        or r.requested_by_id != h.outgoing.employee.user_id
                        or r.from_holder_id != h.outgoing.employee_id or r.to_holder_id != h.incoming.employee_id):
                    return reply({"detail": "Finalized handover and current independent incoming report required."}, 409)
                if item.retired or item.quarantined or item.revision != r.expected_revision or item.custodian_id != r.from_holder_id or item.condition != r.expected_condition:
                    return reply({"detail": "Inventory changed. Reject this stale reconciliation and investigate."}, 409)
                # A mismatch or reported damage/loss never silently transfers custody.
                if r.observed_condition == r.declared_condition and r.observed_condition in USABLE:
                    if h.status != "approved":
                        return reply({"detail": "Rejected handover cannot transfer custody."}, 409)
                    item.custodian_id = r.to_holder_id
                    item.condition = r.observed_condition
                    r.state = "transferred"
                else:
                    # Preserve the recorded condition on conflicting good/worn reports.
                    # Quarantine is separate from any claim that equipment is faulty.
                    if r.observed_condition in ("faulty", "missing"):
                        item.condition = r.observed_condition
                    item.quarantined = True
                    r.state = "exception"
                item.revision += 1
                item.save(update_fields=["custodian", "condition", "revision", "quarantined"])
            else:
                r.state = "rejected"
            r.reviewed_by = user
            r.reviewed_at = timezone.now()
            r.review_note = note
            r.save(update_fields=["state", "reviewed_by", "reviewed_at", "review_note"])
        _audit(user, h.organisation_id, "EquipmentReconciliation", r.pk, "equipment_reconciliation_"+action,
               {"handover_id": h.pk, "equipment_id": item.pk, "branch_id": h.branch_id,
                "state": r.state, "observed_condition": r.observed_condition, "custodian_id": item.custodian_id,
                "inventory_condition": item.condition, "quarantined": item.quarantined, "revision": item.revision, "note": note, "manual_report_only": True})
        return reply(_record(r, user, h))
