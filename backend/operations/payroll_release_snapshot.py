"""Pure exact-decimal aggregation of recorded payroll values; not tax computation."""
from decimal import Decimal
from hashlib import sha256
import json

CENT=Decimal("0.01")
MAX=Decimal("99999999999.99")


def summarize_rows(rows):
    """Rows are (payslip id, employee id, basic, allowances, deductions, net).

    No names, individual amounts or destination details leave the summary.
    The hash binds every exact row and is independent of queryset ordering.
    """
    if not 1<=len(rows)<=10000:
        raise ValueError("A payroll batch must have 1–10000 payslips.")
    seen_slips=set();seen_employees=set();canonical=[]
    totals=[Decimal("0.00") for _ in range(4)]
    for pk,employee,basic,allowances,deductions,net in rows:
        if any(type(v) is not int or not 0<v<2**63 for v in (pk,employee)) or pk in seen_slips or employee in seen_employees:
            raise ValueError("Duplicate or malformed payroll source identifiers.")
        seen_slips.add(pk);seen_employees.add(employee)
        values=(basic,allowances,deductions,net)
        if any(not isinstance(v,Decimal) or not v.is_finite() or v<0 or v>MAX or v!=v.quantize(CENT) for v in values):
            raise ValueError("Invalid exact-decimal payroll amount.")
        if basic+allowances-deductions!=net:
            raise ValueError("Recorded payslip does not balance.")
        for i,v in enumerate(values):totals[i]+=v
        canonical.append([pk,employee,*[format(v,".2f") for v in values]])
    canonical.sort(key=lambda row:row[0])
    digest=sha256(json.dumps(canonical,separators=(",",":"),ensure_ascii=True).encode("ascii")).hexdigest()
    return {"payslip_count":len(rows),"basic":format(totals[0],".2f"),"allowances":format(totals[1],".2f"),
        "deductions":format(totals[2],".2f"),"net_pay":format(totals[3],".2f"),"rows_sha256":digest,"currency":"GHS"}
