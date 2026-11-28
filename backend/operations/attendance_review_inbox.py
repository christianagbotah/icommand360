"""Live internal review reminders, not delivered notifications or contractual SLAs."""
from datetime import timedelta
from django.db.models import Q, F
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from .branch_access import management_scopes
from .attendance_correction_views import _visible, REVIEW_ROLES
from .offline_receipt_views import _manager_rows

REVIEW_WINDOW = timedelta(hours=2)


def _scope_filter(request, qs, prefix):
    for field in ("organisation", "branch"):
        raw=request.query_params.get(field)
        if raw is not None:
            if not raw.isascii() or not raw.isdecimal() or len(raw)>18 or int(raw)<1:
                raise ValidationError({field:"Invalid scope."})
            qs=qs.filter(**{prefix+field+"_id":int(raw)})
    return qs


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def inbox(request):
    user=request.user
    orgs,branches=management_scopes(user,REVIEW_ROLES)
    if not orgs and not branches:
        return Response({"detail":"No authorized management scope."},status=403)
    now=timezone.now()
    threshold=now-REVIEW_WINDOW
    corrections=_visible(user).filter(
        Q(assignment__shift__organisation_id__in=orgs)|Q(assignment__shift__branch_id__in=branches),
        status="pending",created_at__lte=now,
    ).exclude(Q(requested_by=user)|Q(assignment__employee__user=user))
    receipts=_manager_rows(user).filter(state="pending",received_at__lte=now).exclude(
        Q(actor=user)|Q(officer__user=user))
    corrections=_scope_filter(request,corrections,"assignment__shift__")
    receipts=_scope_filter(request,receipts,"")
    summary={"corrections_pending":corrections.count(),"corrections_overdue":corrections.filter(created_at__lte=threshold).count(),
        "receipts_pending":receipts.count(),"receipts_overdue":receipts.filter(received_at__lte=threshold).count()}
    kind=request.query_params.get("kind","correction")
    status=request.query_params.get("status","overdue")
    page=request.query_params.get("page","1")
    if kind not in ("correction","receipt") or status not in ("overdue","all"):
        raise ValidationError({"detail":"Invalid review filter."})
    if not page.isascii() or not page.isdecimal() or len(page)>6 or int(page)<1:
        raise ValidationError({"page":"Invalid page."})
    page=int(page)
    qs=corrections if kind=="correction" else receipts
    field="created_at" if kind=="correction" else "received_at"
    if status=="overdue":
        qs=qs.filter(**{field+"__lte":threshold})
    total=qs.count()
    qs=qs.order_by(field,"pk")
    if kind=="receipt":
        qs=qs.select_related("officer","site","branch")
    rows=[]
    for item in qs[(page-1)*25:page*25]:
        if kind=="correction":
            stamp=item.created_at
            shift=item.assignment.shift
            officer=item.assignment.employee.full_name
            site=shift.site.name
            branch=shift.branch.name if shift.branch_id else "Head office"
            ref=item.assignment_id
        else:
            stamp=item.received_at
            officer=item.officer.full_name
            site=item.site.name
            branch=item.branch.name if item.branch_id else "Head office"
            ref=item.target_id
        due=stamp+REVIEW_WINDOW
        rows.append({"id":item.pk,"kind":kind,"target_id":ref,"officer":officer,
            "site":site,"branch":branch,"submitted_at":stamp.isoformat(),
            "due_at":due.isoformat(),"overdue":due<=now})
    response=Response({"results":rows,"summary":summary,"total":total,"page":page,"page_size":25,
        "target_minutes":120,"as_of":now.isoformat(),
        "notice":"Illustrative internal review targets. Not contractual SLAs, external notifications, physical absence or payroll findings."})
    response["Cache-Control"]="private, no-store"
    return response
