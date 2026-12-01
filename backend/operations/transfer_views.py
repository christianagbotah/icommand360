"""Staff mobility requires HQ approval and explicit operational clearance."""
from django.db import transaction
from django.contrib.auth import get_user_model
from django.db.models import F,Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from . import models
from .branch_access import corporate_orgs, managed_branch_ids
from .control_room_reporting_views import GHANA


REQUEST_ROLES = {"admin", "executive", "operations", "hr"}
DECIDE_ROLES = {"admin", "executive", "operations", "hr"}


class TransferSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    employee_number = serializers.CharField(source="employee.employee_number", read_only=True)
    from_name = serializers.CharField(source="from_branch.name", read_only=True)
    to_name = serializers.CharField(source="to_branch.name", read_only=True)
    requested_by_name = serializers.CharField(source="requested_by.username", read_only=True)
    decided_by_name = serializers.CharField(source="decided_by.username", read_only=True)

    class Meta:
        model = models.StaffTransfer
        fields = [
            "id","organisation","employee","employee_name","employee_number",
            "from_branch","from_name","to_branch","to_name",
            "reason","status","requested_by_name","requested_at",
            "decided_by_name","decided_at","decision_note",
        ]
        read_only_fields = fields


@api_view(["GET", "POST"])
def transfers(request):
    corporate = corporate_orgs(request.user, REQUEST_ROLES)
    branches = managed_branch_ids(request.user, REQUEST_ROLES)
    if not corporate and not branches:
        raise PermissionDenied("Only authorized HR/operations or branch management can access staff transfers.")
    if request.method == "GET":
        qs = models.StaffTransfer.objects.filter(
            Q(organisation_id__in=corporate) |
            Q(from_branch_id__in=branches) |
            Q(to_branch_id__in=branches)
        ).filter(employee__organisation_id=F("organisation_id"),from_branch__organisation_id=F("organisation_id"),
            to_branch__organisation_id=F("organisation_id")).select_related(
            "employee","from_branch","to_branch","requested_by","decided_by").distinct()
        org = request.query_params.get("organisation")
        if org:
            try: qs = qs.filter(organisation_id=int(org))
            except (ValueError, TypeError): raise ValidationError({"organisation":"Invalid organization."})
        branch = request.query_params.get("branch")
        if branch:
            try:
                bid=int(branch)
                qs=qs.filter(Q(from_branch_id=bid)|Q(to_branch_id=bid))
            except (ValueError, TypeError): raise ValidationError({"branch":"Invalid branch."})
        return Response(TransferSerializer(qs[:100], many=True).data)

    data=request.data
    if not isinstance(data,dict):
        raise ValidationError({"detail":"Submit JSON."})
    try:
        values=(data.get("employee"),data.get("to_branch"))
        if any(isinstance(v,bool) or not isinstance(v,(int,str)) for v in values):raise ValueError()
        employee_id,to_id=map(int,values)
        if not (0<employee_id<2**63 and 0<to_id<2**63):raise ValueError()
    except (ValueError, TypeError):
        raise ValidationError({"employee":"Choose a staff member and destination branch."})
    reason=str(data.get("reason") or "").strip()
    if len(reason)<8 or len(reason)>1200:
        raise ValidationError({"reason":"Give a reason between 8 and 1,200 characters."})
    with transaction.atomic():
        employee=models.Employee.objects.select_for_update().filter(pk=employee_id).first()
        dest=models.Branch.objects.filter(pk=to_id,status="active").first()
        if not employee or not employee.branch_id or not dest:
            raise ValidationError({"detail":"Invalid employee or destination branch."})
        if employee.organisation_id!=dest.organisation_id or employee.branch.organisation_id!=employee.organisation_id:
            raise ValidationError({"to_branch":"Cross-company transfers are not permitted."})
        if employee.branch_id==dest.pk:
            raise ValidationError({"to_branch":"Choose a different destination branch."})
        if employee.status!="active":
            raise ValidationError({"employee":"Only active staff can be transferred."})
        if employee.branch.status!="active":
            raise ValidationError({"employee":"Source branch must be active."})
        if employee.organisation_id not in corporate_orgs(request.user,REQUEST_ROLES) and employee.branch_id not in managed_branch_ids(request.user,REQUEST_ROLES):
            raise PermissionDenied("Only management at the source branch or head office may request a transfer.")
        if employee.user_id==request.user.pk:
            raise PermissionDenied("Staff may not request their own management transfer.")
        if models.StaffTransfer.objects.filter(employee=employee,status="pending").exists():
            raise ValidationError({"employee":"This staff member already has a pending transfer."})
        record=models.StaffTransfer(
            organisation_id=employee.organisation_id,employee=employee,from_branch_id=employee.branch_id,
            to_branch=dest,reason=reason,requested_by=request.user,
        )
        record.full_clean()
        record.save()
        models.AuditEvent.objects.create(
            organisation_id=record.organisation_id,actor=request.user,action="request",
            resource="StaffTransfer",resource_id=str(record.pk),
            changes={"employee_id":employee.pk,"from_branch_id":record.from_branch_id,"to_branch_id":dest.pk}
        )
    return Response(TransferSerializer(record).data,status=201)


def clearance_problems(employee):
    now=timezone.now()
    blocking=[]
    if models.Deployment.objects.filter(employee=employee,status__in=["active","scheduled"]).exists():
        blocking.append("End active or scheduled field deployments first")
    if models.Deployment.objects.filter(supervisor=employee,status__in=["active","scheduled"]).exists():
        blocking.append("Reassign active or scheduled supervised deployments first")
    if models.StaffLeaveReview.objects.filter(employee=employee,branch_id=employee.branch_id,
            organisation_id=employee.organisation_id,state__in=("pending","acknowledged"),ends_on__gte=timezone.localdate(timezone=GHANA)).exists():
        blocking.append("Reconcile pending or future reviewed leave before staff transfer")
    if models.ShiftAssignment.objects.filter(employee=employee,shift__ends_at__gt=now).exists():
        blocking.append("Reassign shifts that have not ended yet")
    if models.SiteEquipment.objects.filter(custodian=employee,retired=False).exists():
        blocking.append("Reconcile all tagged equipment custody before transfer")
    if models.EquipmentReconciliation.objects.filter(Q(from_holder=employee)|Q(to_holder=employee),
            state__in=("pending_receiver","pending_review")).exists():
        blocking.append("Resolve pending equipment reconciliations before transfer")
    if models.EquipmentRecovery.objects.filter(expected_holder=employee,state="pending").exists():
        blocking.append("Resolve pending equipment recovery reviews before transfer")
    if models.ShiftHandover.objects.filter(Q(outgoing__employee=employee)|Q(incoming__employee=employee),
            status__in=("pending_receiver","pending_supervisor")).exists():
        blocking.append("Complete or independently reject unresolved shift handovers before transfer")
    if models.ControlRoomCase.objects.filter(assigned_to=employee).exclude(state="closed").exists():
        blocking.append("Reassign or close open control-room cases before transfer")
    if models.PatrolRound.objects.filter(officer=employee,status__in=("scheduled","in_progress")).exists():
        blocking.append("Resolve outstanding scheduled or active patrol rounds before transfer")
    if models.Shift.objects.filter(supervisor=employee,ends_at__gt=now).exists():
        blocking.append("Replace this supervisor on ongoing or upcoming shifts")
    if models.Employee.objects.filter(supervisor=employee,status__in=["active","leave"]).exists():
        blocking.append("Reassign this employee's direct reports first")
    if models.Branch.objects.filter(manager=employee).exists():
        blocking.append("Assign another branch manager first")
    if employee.user_id and models.AccessGrant.objects.filter(user_id=employee.user_id,organisation=employee.organisation,region__isnull=False).exists():
        blocking.append("Review and remove regional access grants before transfer")
    if employee.user_id and models.AccessGrant.objects.filter(
        user_id=employee.user_id, organisation=employee.organisation,
        branch__isnull=True,region__isnull=True,site__isnull=True,client__isnull=True
    ).exists():
        blocking.append("Review and remove organisation-wide access grants before transfer")
    return blocking


@api_view(["POST"])
def transfer_decision(request, pk):
    if not isinstance(request.data,dict):
        raise ValidationError({"detail":"Submit JSON."})
    decision=request.data.get("decision")
    if not isinstance(decision,str) or decision not in {"approve","reject","cancel"}:
        raise ValidationError({"decision":"Choose approve, reject or cancel."})
    note=str(request.data.get("decision_note") or "").strip()
    if len(note)>1200: raise ValidationError({"decision_note":"Decision note is too long."})
    with transaction.atomic():
        record=models.StaffTransfer.objects.select_for_update(of=("self",)).select_related(
            "employee","from_branch","to_branch","requested_by").filter(pk=pk).first()
        if not record: raise ValidationError({"transfer":"Transfer record not found."})
        # Authorisation precedes disclosure of the decision details.
        corporate = corporate_orgs(request.user, DECIDE_ROLES)
        if decision=="cancel":
            if record.requested_by_id!=request.user.pk and record.organisation_id not in corporate:
                raise PermissionDenied("Only requester or head office may cancel this request.")
        elif record.organisation_id not in corporate:
            raise PermissionDenied("A head-office manager must authorize transfers.")
        if record.status!="pending":
            raise ValidationError({"decision":"This request is no longer pending."})
        if (record.employee.organisation_id!=record.organisation_id or record.from_branch.organisation_id!=record.organisation_id or
                record.to_branch.organisation_id!=record.organisation_id):
            raise ValidationError({"transfer":"Transfer scope requires independent reconciliation."})
        if decision=="approve" and request.user.pk in (record.requested_by_id,record.employee.user_id):
            raise PermissionDenied("A different independent reviewer is required.")
        if decision=="approve":
            employee=models.Employee.objects.select_for_update().get(pk=record.employee_id)
            if employee.organisation_id!=record.organisation_id or employee.branch_id!=record.from_branch_id:
                raise ValidationError({"employee":"Staff member's current branch has changed; submit a new request."})
            if employee.status!="active" or record.to_branch.status!="active" or record.from_branch.status!="active":
                raise ValidationError({"employee":"Staff and both branches must be active."})
            if employee.user_id==request.user.pk or record.organisation_id not in corporate_orgs(request.user,DECIDE_ROLES):
                raise PermissionDenied("Current independent head-office authority required.")
            author=get_user_model().objects.filter(pk=record.requested_by_id,is_active=True).first()
            if (author is None or author.pk==employee.user_id or
                (record.organisation_id not in corporate_orgs(author,REQUEST_ROLES) and
                 record.from_branch_id not in managed_branch_ids(author,REQUEST_ROLES))):
                raise ValidationError({"transfer":"Requester no longer has source-branch authority. Reject and submit a fresh request."})
            problems=clearance_problems(employee)
            if problems: raise ValidationError({"clearance":problems})
            prior=employee.branch_id
            employee.branch=record.to_branch
            employee.region=record.to_branch.region
            employee.supervisor=None
            employee.full_clean()
            employee.save(update_fields=["branch","region","supervisor","updated_at"])
            revoked=0
            if employee.user_id:
                # Existing branch, client-site and regional privileges must never follow an employee.
                source_grants=models.AccessGrant.objects.filter(user_id=employee.user_id,
                    organisation_id=record.organisation_id).filter(
                        Q(branch_id=prior) | Q(site__branch_id=prior) | Q(client__branch_id=prior)
                    )
                reassigned_roles=list(source_grants.filter(
                    branch_id=prior,role__in=["guard","supervisor"],
                    region__isnull=True,site__isnull=True,client__isnull=True
                ).values_list("role",flat=True))
                revoked=source_grants.count()
                source_grants.delete()
                for role in set(reassigned_roles):
                    models.AccessGrant.objects.get_or_create(
                        user_id=employee.user_id,organisation=employee.organisation,
                        branch=record.to_branch,role=role,
                    )
            record.status="approved"
            models.AuditEvent.objects.create(
                organisation_id=record.organisation_id,actor=request.user,action="transfer",
                resource="Employee",resource_id=str(employee.pk),
                changes={"from_branch_id":prior,"to_branch_id":record.to_branch_id,
                         "revoked_scoped_grants":revoked,
                         "self_service_roles_reissued":list(set(reassigned_roles)) if employee.user_id else []}
            )
        else:
            record.status="rejected" if decision=="reject" else "cancelled"
            if decision=="reject" and len(note)<5:
                raise ValidationError({"decision_note":"Explain the rejection in at least five characters."})
        record.decided_by=request.user
        record.decided_at=timezone.now()
        record.decision_note=note
        record.full_clean()
        record.save(update_fields=["status","decided_by","decided_at","decision_note"])
        models.AuditEvent.objects.create(
            organisation_id=record.organisation_id,actor=request.user,action=record.status,
            resource="StaffTransfer",resource_id=str(record.pk),
            changes={"employee_id":record.employee_id,"decision":decision}
        )
    return Response(TransferSerializer(record).data)


@api_view(["GET"])
def transfer_destinations(request):
    """Safe branch directory: names/codes only; no roster or financial records."""
    corporate=corporate_orgs(request.user,REQUEST_ROLES)
    branch_grants=managed_branch_ids(request.user,REQUEST_ROLES)
    raw=request.query_params.get("organisation")
    try: org_id=int(raw)
    except (TypeError,ValueError):raise ValidationError({"organisation":"A valid organisation is required."})
    if org_id not in corporate and not models.Branch.objects.filter(
        organisation_id=org_id,pk__in=branch_grants).exists():
        raise PermissionDenied("No permission to request a transfer for this company.")
    qs=models.Branch.objects.filter(organisation_id=org_id,status="active").order_by("name")
    return Response([{"id":b.pk,"name":b.name,"code":b.code} for b in qs])
