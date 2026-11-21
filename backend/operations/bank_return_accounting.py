"""Accounting for source-linked original bank payouts and dated partial returns.

Legacy 0016 full-return records have no return-allocation rows: those remain
a complete per-invoice return without altering their financial history.
"""
from decimal import Decimal

ZERO = Decimal("0.00")


def returned_allocations(reconciliation, as_of=None):
    from . import models
    source = {
        a.pk: a.amount for a in models.SupplierPaymentAllocation.objects.filter(
            plan_id=reconciliation.plan_id
        )
    }
    records = models.SupplierBankReversal.objects.filter(
        reconciliation=reconciliation, status="confirmed"
    )
    if as_of is not None:
        records = records.filter(posting_date__lte=as_of)
    result = {key: ZERO for key in source}
    for record in records.select_related("entry").prefetch_related("lines"):
        lines = list(record.lines.all())
        if lines:
            if sum((item.amount for item in lines), ZERO) != record.entry.amount:
                raise ValueError("Returned invoice allocations disagree with the incoming bank credit.")
            for item in lines:
                if item.allocation_id not in source:
                    raise ValueError("Returned AP allocation no longer matches original payment.")
                result[item.allocation_id] += item.amount
        else:
            # Pre-existing, independently approved full return (migration 0016).
            if record.entry.amount != sum(source.values(), ZERO):
                raise ValueError("Legacy unallocated bank return does not equal original full payment.")
            for key, amount in source.items():
                result[key] += amount
    if any(result[k] > source[k] for k in result):
        raise ValueError("Returned bank credit exceeds the source supplier allocation.")
    return result


def bank_payment_totals(invoice, as_of=None):
    """Return original posted payout, cumulative bank returns, effective paid AP."""
    from . import models
    allocations = models.SupplierPaymentAllocation.objects.filter(
        invoice=invoice, plan__reconciliations__status="confirmed"
    )
    if as_of is not None:
        allocations = allocations.filter(plan__reconciliations__posting_date__lte=as_of)
    sources = list(allocations.select_related("plan"))
    paid = sum((a.amount for a in sources), ZERO)
    reconciliations = {}
    returned = ZERO
    for item in sources:
        if item.plan_id not in reconciliations:
            reconciliations[item.plan_id] = models.SupplierPaymentReconciliation.objects.get(
                plan_id=item.plan_id, status="confirmed"
            )
        returned += returned_allocations(reconciliations[item.plan_id], as_of).get(item.pk, ZERO)
    if returned > paid:
        raise ValueError("Returned bank AP credit exceeds historical supplier payment.")
    return paid, returned, paid - returned
