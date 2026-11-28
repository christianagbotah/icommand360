"""Bound proposal amounts conservatively; never calculate statutory wages."""
from decimal import Decimal

MAX=Decimal("99999999999.99")
CENT=Decimal("0.01")


def validate_adjustment(direction,amount,net,reserved_increases=Decimal("0.00"),reserved_decreases=Decimal("0.00")):
    values=(amount,net,reserved_increases,reserved_decreases)
    if any(not isinstance(v,Decimal) or not v.is_finite() or v<0 or v>MAX or v!=v.quantize(CENT) for v in values):
        raise ValueError("Invalid exact decimal payroll values.")
    if direction not in ("increase","decrease","no_change") or (direction=="no_change" and amount!=0) or (direction!="no_change" and amount<=0):
        raise ValueError("Enter a valid amount matching the selected direction.")
    increases=reserved_increases+(amount if direction=="increase" else Decimal("0.00"))
    decreases=reserved_decreases+(amount if direction=="decrease" else Decimal("0.00"))
    # Do not offset an unposted increase against a proposed deduction.
    if decreases>net or net+increases>MAX:
        raise ValueError("Cumulative unposted proposals exceed the draft payslip range.")
