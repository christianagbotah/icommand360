"""Create internal monthly billing-review reminders, not invoices or charges."""
from datetime import date,timedelta
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from django.db.models import F,Max
from operations.contract_billing_math import billing_month
from operations.contract_invoice_draft_views import (RESOURCE,CREATED,current_day,event_scope,
    check_duplicate,make_snapshot)
from operations.models import AuditEvent,Contract,ScanCheckpoint


ROTATION_KEY="contract-billing:rotation"
WINDOW=12


def month_index(value):
    return value.year*12+value.month-1


def scan_batch(limit=100):
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError("Batch size must be 1–100.")
    today=current_day()
    previous=today.replace(day=1)-timedelta(days=1)
    latest=month_index(previous)
    # Global rotation lock serializes scheduler invocations and advances only
    # with the committed batch. At rollover, prioritize the new completed
    # month, then revisit unfinished older months using their own cursors.
    with transaction.atomic():
        rotation,_=ScanCheckpoint.objects.get_or_create(key=ROTATION_KEY)
        rotation=ScanCheckpoint.objects.select_for_update().get(pk=rotation.pk)
        age=rotation.cursor if rotation.ceiling==latest and rotation.cursor<WINDOW else 0
        year,month_number=divmod(latest-age,12)
        month=date(year,month_number+1,1).strftime("%Y-%m")
        start,last=billing_month(month,today)
        cp,_=ScanCheckpoint.objects.get_or_create(key="contract-billing:"+month)
        cp=ScanCheckpoint.objects.select_for_update().get(pk=cp.pk)
        if cp.cursor==0 or cp.cursor>=cp.ceiling:
            cp.cursor=0
            cp.ceiling=Contract.objects.aggregate(max_id=Max("pk"))["max_id"] or 0
        ids=list(Contract.objects.filter(pk__gt=cp.cursor,pk__lte=cp.ceiling,
            starts_on__lte=last,ends_on__gte=start,status__in=("active","expired"))
            .order_by("pk").values_list("pk",flat=True)[:limit+1])
        more=len(ids)>limit
        ids=ids[:limit]
        created=0
        for pk in ids:
            contract=Contract.objects.select_for_update(of=("self",)).filter(pk=pk,
                branch__isnull=False,branch__organisation_id=F("organisation_id"),
                client__organisation_id=F("organisation_id"),client__branch_id=F("branch_id")).first()
            if contract is None:continue
            try:
                snapshot=make_snapshot(contract,start,last,today,"0.00",today,"calendar_days")
                check_duplicate(contract,start,last,snapshot["number"])
            except ValueError:continue
            events=event_scope(contract,start)
            if events.filter(action__in=(CREATED,"contract_billing_due")).exists():continue
            AuditEvent.objects.create(organisation_id=contract.organisation_id,resource=RESOURCE,
                resource_id=f"{contract.pk}:{month}:scheduled",action="contract_billing_due",
                changes={"contract_id":contract.pk,"branch_id":contract.branch_id,"month":month,
                         "tax_confirmed":False,"issued":False,"posted":False})
            created+=1
        cp.cursor=ids[-1] if more else cp.ceiling
        cp.save(update_fields=["cursor","ceiling","updated_at"])
        rotation.cursor=(age+1)%WINDOW
        rotation.ceiling=latest
        rotation.save(update_fields=["cursor","ceiling","updated_at"])
        return len(ids),created


class Command(BaseCommand):
    help="Schedule bounded internal billing review reminders across the previous twelve completed months."

    def add_arguments(self,parser):
        parser.add_argument("--batch-size",type=int,default=100)

    def handle(self,*args,**options):
        if not settings.IC_CONTRACT_BILLING_SCHEDULER_ENABLED:
            self.stdout.write("CONTRACT_BILLING_SCHEDULER_DISABLED")
            return
        limit=options["batch_size"]
        if not 1<=limit<=100:raise CommandError("Batch size must be 1–100.")
        processed,created=scan_batch(limit)
        self.stdout.write(f"CONTRACT_BILLING_REVIEW_ONLY processed={processed} created={created}")
