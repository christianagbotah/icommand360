"""Exact recorded receivable validation; no accounting or payment side effects."""
from decimal import Decimal
import re

CENT = Decimal('0.01')
MAX = Decimal('9999999999999.99')


def exact_money(value):
    return (isinstance(value, Decimal) and value.is_finite()
            and Decimal('0') <= value <= MAX and value == value.quantize(CENT))


def recorded_balance(subtotal, tax, total, paid):
    if not all(exact_money(value) for value in (subtotal, tax, total, paid)):
        raise ValueError('Invalid recorded invoice or payment amounts.')
    if total <= 0 or total != subtotal + tax or paid > total:
        raise ValueError('Recorded invoice or payments require finance reconciliation.')
    return total - paid


def parse_outstanding(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?', value):
        raise ValueError('Use a positive decimal balance with at most two places.')
    amount = Decimal(value)
    if not exact_money(amount) or amount <= 0:
        raise ValueError('Use a positive decimal balance within the supported range.')
    return amount.quantize(CENT)
