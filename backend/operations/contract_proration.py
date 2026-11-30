from datetime import date
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal('0.01')
MAX = Decimal('9999999999999.99')


def service_subtotal(monthly, first, last, starts, ends, signed, basis):
    if any(type(v) is not date for v in (first, last, starts, ends, signed)):
        raise ValueError('Valid signed contract dates are required.')
    if first > last or starts > ends or signed > starts:
        raise ValueError('Inconsistent contract dates.')
    if not isinstance(monthly, Decimal) or not monthly.is_finite() or not CENT <= monthly <= MAX or monthly != monthly.quantize(CENT):
        raise ValueError('Invalid monthly contract value.')
    begin, finish = max(first, starts), min(last, ends)
    if begin > finish:
        raise ValueError('Contract has no service days in this billing month.')
    days = (finish - begin).days + 1
    month_days = (last - first).days + 1
    if basis not in ('full_month', 'calendar_days'):
        raise ValueError('Select a reviewed billing basis.')
    if days != month_days and basis != 'calendar_days':
        raise ValueError('Partial month requires explicit calendar-day proration approval.')
    subtotal = (monthly * days / month_days).quantize(CENT, rounding=ROUND_HALF_UP)
    if subtotal <= 0:
        raise ValueError('Prorated amount rounds to zero; independent reconciliation required.')
    return begin, finish, days, month_days, subtotal
