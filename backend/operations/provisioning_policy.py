"""Pure optional admission policy; never disables an existing account or duty."""
from datetime import date


def term_status(today, effective, expires):
    if effective is None and expires is None:
        return 'not_configured'
    if (any(type(value) is not date for value in (today, effective, expires))
            or expires <= effective):
        return 'invalid'
    if today < effective:
        return 'not_started'
    if today >= expires:
        return 'expired'
    return 'current'


def admission_error(*, enabled, state, used, limit, increase):
    if not enabled or state == 'not_configured' or increase == 0:
        return None
    if state != 'current':
        return 'New provisioning requires a current approved company plan.'
    if (type(used) is not int or type(limit) is not int or type(increase) is not int
            or used < 0 or limit <= 0 or increase < 0):
        return 'Company capacity requires platform review.'
    if used + increase > limit:
        return 'Company plan capacity reached. Ask head office to review the approved plan.'
    return None
