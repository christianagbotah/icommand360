# Cedar Command360

**Security enterprise operations & management platform** — a private, in-development product for Cedar Integrated Security, Ghana.

> Current status: Initial vertical slice, **not production-ready**. No CCTV integrations, statutory payroll engine, double-entry accounting, AI assistant, offline sync, or external client portal have been implemented yet. No customer or workforce data should be imported without Cedar's approval and a security/privacy review.

## Implemented foundation

- Django 5.2 API with PostgreSQL schema, model validations, session login, CSRF protection and organisation-level access grants.
- Organisation, region, client, site, contract, employee, deployment, shift and shift-assignment records.
- Incident registry and severity tracking.
- Read-only invoice, payment, payroll-run, and employee payslip data models and APIs; payment posting and payroll processing are **not yet enabled**.
- Executive overview based on actual current database records, with workforce, client/site, contract, renewal and receivables aggregates.
- Employee self-service API for assigned shifts and **paid** payslips only.
- Audited create/update/delete on management API endpoints.
- Mobile-responsive Next.js portal with secure sign-in, listings, search, record forms, regional report and alerts.
- Regression tests for cross-organisation access, wrong-organisation foreign keys, guard restrictions, payslip privacy and dashboard calculations.

## Architecture

```
Browser / mobile-friendly Next.js portal (internal only)
  | /api/v1  authenticated Django sessions + CSRF
  v
Django REST API — access policy, validated writes, audit events
  |
  v
Private PostgreSQL database (127.0.0.1 only)
```

Django admin is intended for authorized system administration, not as the final client or field officer UX.
Regional/site/client grants intentionally **do not** provide broad management API access until separately scoped endpoints are built.

## Run backend in development

```bash
cd backend
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
export DJANGO_DEBUG=1
.venv/bin/python manage.py migrate
.venv/bin/python manage.py initialize_cedar
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver 127.0.0.1:8184
```

## Run frontend

```bash
cd frontend
pnpm install
pnpm dev
```

Open http://127.0.0.1:3158 from the same authorized machine. In staging, the app is bound to loopback only.
No public host or DNS has been configured by this repository.

## Test

```bash
cd backend && DJANGO_TESTING=1 .venv/bin/python manage.py test operations.tests
cd ../frontend && pnpm typecheck && pnpm build
```

## Security and production gates

Never expose staging over public HTTP, never hard-code credentials, and never use sample accounts with well-known passwords.
Before live deployment: domain ownership and HTTPS, MFA and login rate limiting, restricted administrator access, backup restoration drills, security review, audit immutability, more complete RBAC, privacy/data retention policy, client acceptance tests, and regulatory review for Ghana payroll/tax.

See `docs/architecture.md` and `docs/implementation-roadmap.md`.
