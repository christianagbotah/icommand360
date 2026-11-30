"""Bounded, cancellable internal handover reminder scanner."""
import json
import signal
from time import monotonic
from django.core.management.base import BaseCommand,CommandError
from operations.handover_reminder_service import scan_handover_reminder_batch


class Command(BaseCommand):
    help="Resume the durable reminder scan; commit one bounded batch at a time."

    def add_arguments(self,parser):
        parser.add_argument("--batch-size",type=int,default=50)
        parser.add_argument("--max-batches",type=int,default=10)
        parser.add_argument("--max-seconds",type=int,default=80)

    def handle(self,*args,**options):
        size,batches,seconds=(options["batch_size"],options["max_batches"],options["max_seconds"])
        if not 1<=size<=100 or not 1<=batches<=20 or not 1<=seconds<=90:
            raise CommandError("Use batch size 1–100, max batches 1–20 and max seconds 1–90.")
        stopping=False
        def stop(signum,frame):
            nonlocal stopping
            stopping=True
        handlers={sig:signal.signal(sig,stop) for sig in (signal.SIGINT,signal.SIGTERM)}
        started=monotonic()
        totals={"processed":0,"created":0,"batches":0,"cycle_complete":False}
        try:
            while not stopping and totals["batches"]<batches and monotonic()-started<seconds:
                result=scan_handover_reminder_batch(limit=size)
                totals["processed"]+=result["processed"]
                totals["created"]+=result["created"]
                totals["batches"]+=1
                totals["cycle_complete"]=result["cycle_complete"]
                if result["cycle_complete"]:
                    break
        finally:
            for sig,handler in handlers.items():
                signal.signal(sig,handler)
        self.stdout.write(json.dumps({"handover_reminder_scan":"interrupted" if stopping else "ok",
            **totals,"elapsed_seconds":round(monotonic()-started,2),"external_delivery":False}))
