# Architecture decision record — Cedar Command360

**Date:** 2026-11-20  
**Decision:** Django REST + PostgreSQL core, Next.js for internal portal, future React Native offline-first field application, and separate Wagtail CMS for Cedar's public website.

## Why not Wagtail for everything?

Wagtail is a strong CMS for pages, editorial workflow, publishing and media management. A security operations ERP needs structured transactional workflows, strict access policies, payroll and finance controls, scheduling, incident evidence, independent audit trails, and integrations. Django models and domain services support those requirements directly. Wagtail can share Django infrastructure for the separate website if needed, but content editing is not the authorization boundary for enterprise data.

## Domain separation

- Organisation → region → client → site → contract → workforce deployment
- Employee → supervisor hierarchy; site deployment; shift roster and attendance
- Incident → site, control-room triage, escalation and case lifecycle
- Contract → billing terms → invoice → recorded payments → financial ledger (later)
- Payroll → period → approved payslips → disbursement (later)
- Device → camera/checkpoint/gate/asset → events (later; via approved adapters)
- Training → certifications, renewals, competency matrices (later)
- Client portal → strictly client-specific invoices, sites, reports (later)

## Security boundaries

- No tenant data is returned absent an authorised organisation-wide grant.
- Supervisor, site, regional and client grants remain explicitly denied on broad endpoints.
- Cross-organisation record links are validated inside atomic transactions.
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
