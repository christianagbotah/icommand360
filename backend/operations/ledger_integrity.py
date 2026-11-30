"""Pure exact-decimal guards for independent manual journal decisions."""
from decimal import Decimal

ZERO = Decimal('0.00')
CENT = Decimal('0.01')
MAX = Decimal('9999999999999.99')


def reserved_reference(reference):
    return isinstance(reference, str) and reference.strip().upper().startswith(('SYS-', 'RV-'))


def exact_amount(value):
    return (isinstance(value, Decimal) and value.is_finite()
            and ZERO <= value <= MAX and value == value.quantize(CENT))


def balanced_total(lines):
    """Lines are (account identifier, debit, credit); reject malformed imports."""
    rows = list(lines)
    if not 2 <= len(rows) <= 50:
        raise ValueError('Manual journals require 2–50 accounting lines.')
    accounts = set()
    debits = credits = ZERO
    for account, debit, credit in rows:
        if type(account) is not int or account <= 0:
            raise ValueError('Invalid journal account.')
        if not exact_amount(debit) or not exact_amount(credit) or (debit > ZERO) == (credit > ZERO):
            raise ValueError('Each journal line must have exactly one positive, exact-cent amount.')
        accounts.add(account)
        debits += debit
        credits += credit
    if len(accounts) < 2 or debits <= ZERO or debits != credits:
        raise ValueError('Journal requires equal positive debits and credits in distinct accounts.')
    return debits
