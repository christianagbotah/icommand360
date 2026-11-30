from decimal import Decimal

ZERO = Decimal('0.00')
CENT = Decimal('0.01')
MAX = Decimal('9999999999999.99')


def money(value, positive=False):
    if (not isinstance(value, Decimal) or not value.is_finite() or not ZERO <= value <= MAX
            or value != value.quantize(CENT) or (positive and value == ZERO)):
        raise ValueError('Invalid exact-cent amount.')
    return value


def accounts(*ids):
    if any(type(pk) is not int or not 0 < pk < 2**63 for pk in ids) or len(set(ids)) != len(ids):
        raise ValueError('Use distinct valid ledger accounts.')


def issue_lines(ar, revenue, tax_account, subtotal, tax):
    money(subtotal, True)
    money(tax)
    total = money(subtotal + tax, True)
    accounts(ar, revenue, *([tax_account] if tax else []))
    if not tax and tax_account is not None:
        raise ValueError('Zero-tax invoice must not include a tax account.')
    return [(ar, total, ZERO), (revenue, ZERO, subtotal)] + ([(tax_account, ZERO, tax)] if tax else [])


def receipt_lines(ar, cash, amount, outstanding):
    accounts(ar, cash)
    money(amount, True)
    money(outstanding)
    if amount > outstanding:
        raise ValueError('Receipt exceeds outstanding receivable.')
    return [(cash, amount, ZERO), (ar, ZERO, amount)]


def reverse_lines(lines):
    rows = list(lines)
    if not 2 <= len(rows) <= 3:
        raise ValueError('Invalid source journal line count.')
    accounts(*(pk for pk, _, _ in rows))
    for _, debit, credit in rows:
        money(debit)
        money(credit)
        if (debit > ZERO) == (credit > ZERO):
            raise ValueError('Source journal must have one positive side per line.')
    if sum(d for _, d, _ in rows) != sum(c for _, _, c in rows):
        raise ValueError('Source journal is unbalanced.')
    return [(pk, credit, debit) for pk, debit, credit in rows]
