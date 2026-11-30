"""Pure decimal checks for customer credit proposals; no accounting side effects."""
from decimal import Decimal
import re

CENT=Decimal("0.01")
MAX=Decimal("9999999999999.99")


def parse_money(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,13}(?:\.[0-9]{1,2})?",value):
        raise ValueError("Use a decimal string with at most two places.")
    amount=Decimal(value).quantize(CENT)
    if amount>MAX:
        raise ValueError("Amount too large.")
    return amount


def credit_capacity(subtotal,tax,paid,reserved_subtotal,reserved_tax,requested_subtotal,requested_tax):
    values=(subtotal,tax,paid,reserved_subtotal,reserved_tax,requested_subtotal,requested_tax)
    if any(not isinstance(v,Decimal) or not v.is_finite() or v<0 or v>MAX or v!=v.quantize(CENT) for v in values):
        raise ValueError("Invalid recorded monetary values.")
    requested=requested_subtotal+requested_tax
    if requested<=0:
        raise ValueError("Credit must be positive.")
    if reserved_subtotal+requested_subtotal>subtotal or reserved_tax+requested_tax>tax:
        raise ValueError("Credit exceeds the original subtotal or tax.")
    outstanding=subtotal+tax-paid-reserved_subtotal-reserved_tax
    if requested>outstanding or requested>MAX:
        raise ValueError("Credit exceeds unreserved recorded receivable. Refunds require a separate process.")
    return requested
