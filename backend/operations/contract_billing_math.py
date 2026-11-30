"""Conservative monthly contract billing; no implicit tax or proration."""
from calendar import monthrange
from datetime import date
from decimal import Decimal
import re

CENT = Decimal('0.01')
MAX = Decimal('9999999999999.99')


def billing_month(value, today):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}',value):
        raise ValueError('Choose a billing month in YYYY-MM format.')
    try:
        first = date.fromisoformat(value+'-01')
        last = first.replace(day=monthrange(first.year,first.month)[1])
    except ValueError as exc:
        raise ValueError('Invalid billing month.') from exc
    distance = (today.year-first.year)*12+today.month-first.month
    if not 1 <= distance <= 12:
        raise ValueError('Choose one of the previous twelve completed calendar months.')
    return first,last


def draft_number(contract_id, month):
    if type(contract_id) is not int or not 0 < contract_id < 2**63:
        raise ValueError('Invalid contract identifier.')
    if not isinstance(month,date) or month.day != 1:
        raise ValueError('Invalid billing month start.')
    return f'SYS-CI-{contract_id}-{month:%Y%m}'


def quote(subtotal, tax_text, currency):
    if currency != 'GHS':
        raise ValueError('Only Ghana cedi contracts are supported by this workflow.')
    if (not isinstance(subtotal,Decimal) or not subtotal.is_finite()
            or not CENT <= subtotal <= MAX or subtotal != subtotal.quantize(CENT)):
        raise ValueError('Contract subtotal must be positive and exact to two decimal places.')
    if not isinstance(tax_text,str) or not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,2})?',tax_text):
        raise ValueError('Enter the independently determined tax as an exact decimal amount, including zero if applicable.')
    tax = Decimal(tax_text).quantize(CENT)
    total = subtotal+tax
    if total > MAX:
        raise ValueError('Invoice total exceeds the supported amount.')
    return subtotal.quantize(CENT),tax,total.quantize(CENT)
