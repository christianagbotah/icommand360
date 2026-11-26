"""Recipient-only, live-authorized internal handover notification endpoints."""
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from .models import HandoverReminder, ShiftHandover
from .handover_reminder_service import eligible_reminders


def _response(data, status=200):
    response = Response(data, status=status)
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_handover_reminders(request):
    rows = eligible_reminders(request.user)
    # Count before the display cap; older actionable reminders stay visible in
    # the handover overdue register. No incident notes or equipment are exposed.
    unread = rows.filter(read_at__isnull=True).count()
    messages = rows.order_by(F("read_at").asc(nulls_first=True), "-created_at", "-pk")[:100]
    return _response({
        "results": [{
            "id": item.pk, "handover": item.handover_id,
            "stage": item.stage, "due_at": item.due_at.isoformat(),
            "created_at": item.created_at.isoformat(),
            "read_at": item.read_at.isoformat() if item.read_at else None,
        } for item in messages],
        "unread": unread, "limit": 100,
        "notice": "Internal follow-up only; reading does not acknowledge or approve a handover.",
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def read_handover_reminder(request, message_id):
    with transaction.atomic():
        # Serialize with the workflow decision before rechecking scope.
        handover_id = HandoverReminder.objects.filter(
            pk=message_id, recipient=request.user
        ).values_list("handover_id", flat=True).first()
        if handover_id is None:
            return _response({"detail": "Reminder not found."}, 404)
        ShiftHandover.objects.select_for_update().get(pk=handover_id)
        if not eligible_reminders(request.user).filter(pk=message_id).exists():
            return _response({"detail": "Reminder not found."}, 404)
        item = HandoverReminder.objects.select_for_update().get(pk=message_id)
        if item.read_at is None:
            item.read_at = timezone.now()
            item.save(update_fields=["read_at"])
        return _response({"read_at": item.read_at.isoformat()})
