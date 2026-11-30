"""Opt-in branch invitation provisioning; no plaintext credentials, and no invite links in API responses."""
import hashlib
import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from . import models
from .branch_access import corporate_orgs
from . import tenant_provisioning as admission


ALLOWED_ROLES = {"admin","operations","hr","finance"}
HQ_ROLES = {"admin", "executive"}
DEMO_SLUG = "icommand360-demo"


def private_response(data, status=200):
    response=Response(data,status=status)
    response["Cache-Control"]="private, no-store"
    return response


def live_inviter(user_id, organisation_id):
    user=get_user_model().objects.filter(pk=user_id,is_active=True).first()
    return user is not None and organisation_id in corporate_orgs(user,HQ_ROLES)


def scoped_invitations():
    return models.BranchInvitation.objects.filter(branch__organisation_id=F("organisation_id"))


def invite_data(invite):
    return {
        "id":str(invite.public_id),"organisation":invite.organisation_id,
        "branch":invite.branch_id,"branch_name":invite.branch.name,
        "email":invite.email,"role":invite.role,
        "created_at":invite.created_at,"expires_at":invite.expires_at,
        "status":invite.status,
    }


def invite_ready():
    origin=settings.IC_PORTAL_ORIGIN
    try:
        url=urlsplit(origin)
        url.port
    except (ValueError,TypeError):
        return False
    return (settings.IC_BRANCH_INVITES_ENABLED
            and url.scheme=="https" and bool(url.hostname) and not url.username and not url.password
            and url.path in ("","/") and not url.query and not url.fragment
            and bool(settings.DEFAULT_FROM_EMAIL) and bool(settings.EMAIL_HOST))


@api_view(["GET","POST"])
def invitations(request):
    corporate=corporate_orgs(request.user,{"admin","executive"})
    if not corporate:
        raise PermissionDenied("Only head-office executives or administrators can invite branch management.")
    if request.method=="GET":
        qs=scoped_invitations().filter(organisation_id__in=corporate).select_related("branch").order_by("-created_at")
        org=request.query_params.get("organisation")
        if org:
            try: qs=qs.filter(organisation_id=int(org))
            except (TypeError,ValueError): raise ValidationError({"organisation":"Invalid organisation."})
        return private_response([invite_data(i) for i in qs[:100]])
    if not invite_ready():
        raise ValidationError({"email":"Secure HTTPS portal and outgoing SMTP must be configured before inviting managers."})
    data=request.data
    if not isinstance(data,dict):raise ValidationError({"detail":"Submit a JSON object."})
    raw_branch=data.get("branch")
    if isinstance(raw_branch,bool) or not isinstance(raw_branch,(int,str)) or not re.fullmatch(r"[0-9]{1,19}",str(raw_branch)):
        raise ValidationError({"branch":"Choose an active branch."})
    try: branch_id=int(raw_branch)
    except (ValueError,TypeError):raise ValidationError({"branch":"Choose an active branch."})
    if not 0<branch_id<2**63:raise ValidationError({"branch":"Choose an active branch."})
    branch=models.Branch.objects.filter(pk=branch_id,organisation_id__in=corporate,status="active").exclude(organisation__slug=DEMO_SLUG).select_related("organisation").first()
    if not branch: raise PermissionDenied("You may invite only to your company's active branches.")
    email=str(data.get("email") or "").strip().lower()
    role=str(data.get("role") or "")
    if role not in ALLOWED_ROLES:
        raise ValidationError({"role":"Choose branch administrator, operations, HR or finance."})
    from django.core.validators import validate_email
    try:validate_email(email)
    except DjangoValidationError:raise ValidationError({"email":"Enter a valid email address."})
    if get_user_model().objects.filter(email__iexact=email).exists():
        raise ValidationError({"email":"An existing account cannot be invited through new-user onboarding; use a separate access assignment workflow."})
    if models.BranchInvitation.objects.filter(
        created_by=request.user, created_at__gte=timezone.now()-timedelta(hours=1)).count()>=5:
        raise ValidationError({"email":"Hourly invitation limit reached. Try again later."})
    if models.BranchInvitation.objects.filter(
        email__iexact=email,
        accepted_at__isnull=True,revoked_at__isnull=True,expires_at__gt=timezone.now()
    ).exists():
        raise ValidationError({"email":"An active invitation already exists for this email."})
    secret=secrets.token_urlsafe(40)
    token_hash=hashlib.sha256(secret.encode()).hexdigest()
    with transaction.atomic():
        # Plan lock precedes user and branch locks in admission paths.
        admission.lock_organisation(branch.organisation_id)
        # Serialize same-inviter rate checks and recheck live branch/authority.
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        branch=models.Branch.objects.select_for_update(of=("self",)).filter(pk=branch.pk,status="active",organisation_id=branch.organisation_id).exclude(organisation__slug=DEMO_SLUG).select_related("organisation").first()
        if branch is None or not live_inviter(request.user.pk,branch.organisation_id):
            raise PermissionDenied("Invitation authorization changed.")
        admission.require_capacity(branch.organisation_id,"accounts")
        now=timezone.now()
        if models.BranchInvitation.objects.filter(created_by=request.user,created_at__gte=now-timedelta(hours=1)).count()>=5:
            raise ValidationError({"email":"Hourly invitation limit reached. Try again later."})
        if models.BranchInvitation.objects.filter(email__iexact=email,accepted_at__isnull=True,revoked_at__isnull=True,expires_at__gt=now).exists():
            raise ValidationError({"email":"An active invitation already exists for this email."})
        invite=models.BranchInvitation(
            organisation=branch.organisation,branch=branch,email=email,role=role,
            token_hash=token_hash,created_by=request.user,
            expires_at=timezone.now()+timedelta(hours=48),
        )
        invite.full_clean()
        invite.save()
        invite_url=f"{settings.IC_PORTAL_ORIGIN}/join#token={secret}"
        try:
            send_mail(
                "Your iCommand360 branch invitation",
                f"You have been invited to manage {branch.name} for {branch.organisation.name} as {role}.\n\n"
                f"Complete account setup using the secure one-time link below, valid for 48 hours:\n"
                f"{invite_url}\n\nIf this was unexpected, ignore the invitation.\n",
                settings.DEFAULT_FROM_EMAIL,[email],fail_silently=False,
            )
        except Exception:
            # Rollback invitation if email provider rejects the message. Never report SMTP credentials.
            raise ValidationError({"email":"The invitation could not be sent. Please check the configured mail service."})
        models.AuditEvent.objects.create(
            organisation=branch.organisation,actor=request.user,action="invite",
            resource="BranchInvitation",resource_id=str(invite.public_id),
            changes={"branch_id":branch.pk,"role":role}
        )
    return private_response(invite_data(invite),status=201)


@api_view(["POST"])
def revoke_invitation(request, public_id):
    corporate=corporate_orgs(request.user,{"admin","executive"})
    with transaction.atomic():
        invite=scoped_invitations().select_for_update(of=("self",)).filter(
            public_id=public_id,organisation_id__in=corporate).first()
        if not invite:raise PermissionDenied("Invitation not available to this administrator.")
        if invite.status!="pending":
            raise ValidationError({"invitation":"Only pending invitations may be revoked."})
        invite.revoked_at=timezone.now()
        invite.save(update_fields=["revoked_at"])
        models.AuditEvent.objects.create(
            organisation=invite.organisation,actor=request.user,action="revoke",
            resource="BranchInvitation",resource_id=str(invite.public_id),
            changes={"branch_id":invite.branch_id}
        )
    return private_response(invite_data(invite))


class InviteAcceptThrottle(AnonRateThrottle):
    rate="30/hour"


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([InviteAcceptThrottle])
def accept_invitation(request):
    if not invite_ready():
        raise ValidationError({"detail":"Secure account registration is not enabled."})
    if not isinstance(request.data,dict):raise ValidationError({"detail":"Submit a JSON object."})
    secret=request.data.get("token")
    username=request.data.get("username")
    password=request.data.get("password")
    if not isinstance(secret,str) or not isinstance(username,str) or not isinstance(password,str):
        raise ValidationError({"detail":"Valid invitation, username and password are required."})
    if len(secret)<30 or len(secret)>160 or not re.fullmatch(r"[A-Za-z0-9_-]+",secret):
        raise ValidationError({"token":"Invalid or expired invitation."})
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,40}",username):
        raise ValidationError({"username":"Use 3–40 letters, numbers, underscores, periods or hyphens."})
    if not 12<=len(password)<=256:
        raise ValidationError({"password":"Password must be 12–256 characters."})
    user_model=get_user_model()
    token_hash=hashlib.sha256(secret.encode()).hexdigest()
    with transaction.atomic():
        invite_org=scoped_invitations().filter(token_hash=token_hash).values_list("organisation_id",flat=True).first()
        if invite_org is None:raise ValidationError({"token":"Invalid or expired invitation."})
        admission.lock_organisation(invite_org)
        invite=scoped_invitations().select_for_update(of=("self",)).select_related("branch","organisation").exclude(organisation__slug=DEMO_SLUG).filter(organisation_id=invite_org,
            token_hash=token_hash,accepted_at__isnull=True,revoked_at__isnull=True,
            expires_at__gt=timezone.now(),branch__status="active").first()
        if (invite is None or invite.role not in ALLOWED_ROLES or
                not live_inviter(invite.created_by_id,invite.organisation_id)):
            raise ValidationError({"token":"Invalid or expired invitation."})
        if user_model.objects.filter(username__iexact=username).exists():
            raise ValidationError({"username":"That username is already taken."})
        if user_model.objects.filter(email__iexact=invite.email).exists():
            raise ValidationError({"email":"An account with this email already exists."})
        admission.require_capacity(invite.organisation_id,"accounts")
        candidate=user_model(username=username,email=invite.email,is_staff=False,is_superuser=False,is_active=True)
        try:validate_password(password,user=candidate)
        except DjangoValidationError as exc:raise ValidationError({"password":exc.messages})
        candidate.set_password(password)
        try:
            with transaction.atomic():
                candidate.full_clean()
                candidate.save()
        except (DjangoValidationError,IntegrityError):
            raise ValidationError({"detail":"Account details unavailable or invalid."})
        grant=models.AccessGrant(user=candidate,organisation=invite.organisation,branch=invite.branch,role=invite.role)
        grant.full_clean()
        grant.save()
        invite.accepted_at=timezone.now()
        invite.accepted_user=candidate
        invite.save(update_fields=["accepted_at","accepted_user"])
        models.AuditEvent.objects.create(
            organisation=invite.organisation,actor=candidate,action="accept",
            resource="BranchInvitation",resource_id=str(invite.public_id),
            changes={"branch_id":invite.branch_id,"role":invite.role}
        )
    return private_response({"ok":True,"message":"Account created. Sign in using your new username and password."},status=201)
