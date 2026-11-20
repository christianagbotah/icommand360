# Architecture decision record — iCommand360

**Date:** 2026-11-20  
**Decision:** Django REST + PostgreSQL core, Next.js for internal portal, future React Native offline-first field application, and separate Wagtail CMS for Cedar's public website.

## Why not Wagtail for everything?

Wagtail is a strong CMS for pages, editorial workflow, publishing and media management. A security operations ERP needs structured transactional workflows, strict access policies, payroll and finance controls, scheduling, incident evidence, independent audit trails, and integrations. Django models and domain services support those requirements directly. Wagtail can share Django infrastructure for the separate website if needed, but content editing is not the authorization boundary for enterprise data.

## Domain separation

- Organisation → head office / branches → regions and security sites → branch-owned clients, contracts, staff and workforce deployments
- Employee → supervisor hierarchy; site deployment; shift roster and attendance
- Incident → site, control-room triage, escalation and case lifecycle
- Contract → billing terms → invoice → recorded payments → financial ledger (later)
- Payroll → period → approved payslips → disbursement (later)
- Device → camera/checkpoint/gate/asset → events (later; via approved adapters)
- Training → certifications, renewals, competency matrices (later)
- Client portal → strictly client-specific invoices, sites, reports (later)

## Security boundaries

- Tenant data is available only with a role grant for the organisation (corporate) or a specific branch (branch-scoped); branch grants never imply organisation-wide access.
- Supervisor, site, regional and client grants remain explicitly denied on broad endpoints. Branch managers may use their own branch operational endpoints; only head office can add or change branches and regions.
- Cross-organisation and cross-branch record links are validated inside atomic transactions.
- Guards see only their own shift assignments and **paid** payslips.
- Management API mutations log actor, action, resource and changed field names.
- No passwords, biometric identifiers, CCTV streams or sensitive evidence are recorded in audit event payloads.
- Database only listens on a loopback address on the development VPS.
- Server secrets are outside Git and are file-permission restricted.

## Critical unfinished work

- Object-level authorisation for regional managers and scoped site supervisors.
- Approved payroll calculations, tax parameters, SSNIT, payslip signoff, financial postings and reversals.
- Double-entry journal, bank reconciliations, cashbook, client profitability and multi-currency handling.
- Patrol/guard tour checkpoints, geofencing, NFC/QR, offline capture and anti-spoofing.
- Incident evidence chain-of-custody, CCTV access restrictions and control-room integrations.
- Offline sync: scoped encryption, conflict resolution, idempotency and revocation.
- MFA, enterprise SSO, login attempt controls, session invalidation and immutable security logs.
- Backups, restore drills, disaster recovery and external penetration testing.
- Separate Wagtail public website remediation and content migration.


## Reusable tenant identity (2026-11-20)

The application name is **iCommand360**, and Cedar Integrated Security is the pilot tenant.
Each organization has an `OrganisationBranding` record (one-to-one) carrying logo, short name, portal colors, marketing colors, a selected public website template, public marketing copy and a validated, tenant-defined service list.

Theme read/write operations require a tenant grant; company-wide administrator/executive roles alone may edit. Only a deliberately published marketing profile is publicly queryable, returning no people, contracts, payroll or incidents. Company websites are unpublished by default. Domain verification and a content-managed Wagtail site remain future work.

Tenant provisioning runs `create_tenant` and must not seed real or simulated staff/clients or create default passwords. The current database uses scoped foreign keys and authorization checks; **it does not claim physical database-per-tenant isolation**. Before wider commercial SaaS launch, complete systematic tenant cross-boundary authorization tests, audit strengthening, MFA, backup restoration and isolation architecture reviews.

## Branch operations (2026-11-20)

Each organisation has exactly one head-office branch and any number of operating branches. The corporate dashboard can aggregate all branch data or select one branch; branch roles see only authorised records. See `docs/branch-operations.md`.
