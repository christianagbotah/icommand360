# iCommand360 — Delivery plan

This backlog is a plan, **not a claim that items are implemented**.

## Phase A — In progress (core operations)
1. Enterprise setup, department/branch/region/site hierarchy and permissions
2. Employee profiles, job families, rank, next-of-kin and certification register
3. Client profiles, service agreements, contract rate cards and renewal workflows
4. Personnel deployment, post assignments and shift planning
5. Incident register, escalation, corrective action and report exports
6. CEO dashboard: clients, personnel, regions, supervisors, contract renewals and collections

## Phase B — Service delivery
7. Guard mobile app with offline-first roster and authenticated check-in/out
8. Supervisor patrol routes, post inspections, checkpoints, guard tour evidence
9. Control-room incident command, CCTV integration adapters, alerts and evidence safeguards
10. Equipment/assets inventory, uniforms, radios, vehicle service and maintenance
11. Client SLA scorecards, compliance visits and satisfaction surveys
12. Client self-service portal with restricted site reports and invoices

## Phase C — Finance and people
13. Payroll engine: allowances, overtime, deductions, taxes, pensions, payslips, approvals and bank export
14. Client billing: staffing rates, shift exceptions, automatic drafts, invoices, receipts, credit notes and dunning
15. General ledger, receivables, payables, journal entries, cash/bank reconciliation and trial balance
16. Purchasing, supplier contracts, inventory valuation and expense approvals
17. Employee leave, grievances, appraisals, training, recruitment, onboarding and offboarding
18. Executive profitability by site, client, department and region

## Phase D — AI, integrations, compliance
19. Permission-aware executive natural-language search of authorized company data
20. Forecast staffing shortages, expiring documents, contract renewal risks and receivables
21. Explainable AI incident triage with human approvals and audit
22. CCTV/security event vendor APIs where explicitly licensed and permitted
23. Ghana regulatory/legal review for privacy, labour, tax and pensions
24. Wagtail public website redesign and SEO security remediation
25. Offline quality assurance, staged client pilot, penetration test, resilience testing and disaster recovery

## CEO demonstration path
Search a region → filter supervisors → show assigned officers and client sites → view live roster → open contracted rates and upcoming renewals → show outstanding invoice balance → check incidents and site performance. Initial APIs cover parts of this path; billing automation, scoped supervisor access and AI are not implemented yet.


## Multi-company commercial rollout

- [x] Product rebranded as iCommand360 with Cedar as pilot tenant.
- [x] Tenant provisioning command, with no seeded business data or default passwords.
- [x] Separate portal and public-website branding, permission-controlled editing.
- [x] Four initial website templates, service catalogue editing and live editor preview (marketing layouts, not yet a complete CMS).
- [x] Published/unpublished flag and safe public-only marketing API.
- [ ] Full tenant lifecycle: owner invitations, verified email, membership and subscription management.
- [ ] Plan entitlements, business-specific service modules, domain verification and verified DNS/TLS.
- [ ] CMS-backed public site pages, media library, SEO, blog, multilingual content and contact forms.
- [ ] White-label mobile identity, push notifications, per-client SMS/email templates.
- [ ] Tenant-specific backups/restore procedures and independent data isolation assurance.

## Head Office / Branch implementation (2026-11-20)

- [x] Head Office created per organisation with backfill migration preserving preexisting records.
- [x] Branch CRUD and region creation restricted to head-office executives/admins.
- [x] Branch-linked clients, sites, personnel, deployments, shifts, incidents, contracts, invoices, payment and payroll registers.
- [x] Branch management grants, cross-branch relationship validation and management data isolation.
- [x] Consolidated HQ dashboard with individual branch summary cards and scope dropdown.
- [x] Branch-scope regression tests, including inaccessible sibling branches and prohibited branch creation.
- [x] Branch manager **new-user** invitation flow with 48-hour one-time link, scoped account creation and revocation. Email disabled until verified HTTPS/SMTP.
- [x] HQ-approved permanent staff transfers, operational clearance and audited branch access revocation.
- [ ] Existing-account branch-role assignment and manager employment/profile linkage.
- [ ] Future-dated staff moves, temporary secondment, equipment clearance and HR/payroll handover.
- [ ] Complete branch-level general ledger, procurement, cash advance and inter-branch accounting.
- [ ] Staff/client transfers with HQ approval, evidence and immutable audit.

## Branch governance and financial controls (November 2026)

- [x] Existing-company-account role assignment and revocation for scoped branch management.
- [x] Branch/category/month budgets with controlled HQ creation, ceilings, and freeze/adjust workflows.
- [x] Branch spending requests, separate HQ approval, anti-overspend locks and audit history.
- [x] External payment reference recording requiring a separate approving vs settlement officer.
- [ ] Vendor procurement, PO-to-expense matching, receipt/document attachments and advance settlement.
- [ ] Full chart of accounts, journal engine, tax handling, period locking, bank reconciliation and accounts payable.
- [ ] Live Hubtel/bank disbursement only after production integrations, identity verification and automated settlement checks.
- [ ] Paginated and searchable enterprise account directory with MFA/SSO provisioning and formal account deactivation policies.


## Company general ledger and monthly financial close

- [x] Multi-tenant company chart of accounts with account type / parent validation, head-office creation and optional starter security-company account template.
- [x] Branch-attributed journals with balanced two-sided lines, decimal money, account validation and unique company references.
- [x] Two-person draft-to-post authority, immutable published ledger lines and reasoned reverse/void flows.
- [x] HQ monthly accounting periods with no posting to locked periods, and no closure until pending drafts are resolved.
- [x] Posted-only trial balance, branch operating-income summaries, HQ consolidation and CSV export.
- [ ] Supplier management, purchase orders, goods receipts, supplier invoices, staff reimbursements and invoice matching.
- [ ] Idempotent source event posting for verified AR, AP, invoices, receipts and payroll.
- [ ] General ledger trial balance account opening, period close reconciliation, audited year-end roll-forward, balance sheet, cash flow and statutory reporting.
- [ ] Multi-currency tenants and exchange-rate revaluation for markets beyond the Ghana cedi.


## Supplier procurement and source-linked AP accounting

- [x] Company-scoped supplier creation, controlled edits, activation and retention of historical orders.
- [x] Branch purchase orders and coded line items with independent HQ approvals.
- [x] Independent goods/service receipt evidence and quantity-overrun prevention.
- [x] Supplier invoice validation against original purchase orders and independently verified quantities.
- [x] Exactly-once matched supplier invoice accrual with atomically linked balanced double-entry general ledger posting.
- [ ] Purchase budget encumbrances and spend-to-PO controls.
- [ ] Supplier credit notes, invoice corrections, tax invoices, return-to-vendor workflows.
- [ ] Verified supplier payments and bank reconciliations; supplier ageing and AP statement.
- [ ] Production evidence attachments, bulk imports and browser-based operating UAT.


## Source-linked supplier credits and AP ageing

- [x] Tenant/branch scoped supplier billing-quantity credits with independent head-office decision, audit events and original invoice retention.
- [x] Exactly-once AP-reducing journal entry, preserving original asset/expense and liability accounts with immutable double-entry financial history.
- [x] Credit-aware PO three-way matching so corrected supplier invoices can reuse credited (previously verified) billing quantities without duplicating liabilities.
- [x] Open-period posting requirements, locked-period safety, over-credit limits and protection against generic reversing of both source-linked AP invoice and credit journals.
- [x] Cutoff-date supplier payables ageing and branch/consolidated overdue amounts net of posted credits, CSV download and accurate no-bank-payment disclaimers.
- [ ] Supplier tax credit notes, VAT/withholding reconciliation, inventory return/inspection and price-only credits.
- [ ] Verified bank disbursement allocation to payables and bank statement reconciliation.
- [ ] Purchase-order budget reservations, three-way-match evidence uploads and approval delegations.

## Branch purchase-order budget reservations

- [x] Link branch purchase orders to the relevant month/category operating budget at submission.
- [x] Block new unbudgeted purchase orders when a monthly branch budget exists, and prevent unbudgeted pending approvals from bypassing a newly configured allocation.
- [x] Independently authorized PO and operating-expense approvals share one locked category budget ceiling; overcommitments and lowered ceilings are rejected.
- [x] Separate pending PO demand, approved PO commitments, approved operating expense allocations, net invoiced GL accruals, and available budget funds in responsive finance UI.
- [x] Preserve original PO commitments across accruals and supplier credit corrections without a duplicated budget charge.
- [ ] Approved PO close/partial variation, release of genuinely unused authorization, cross-month carry forward, and cost-center line allocation.
- [ ] Cross-source duplicate detection for separate ExpenseRequest and purchase order entry of the same intended payment.


## Approved purchase order close-out and release of unused commitments

- [x] Audited request-and-HQ-decision workflow for final closure, with mandatory evidence reference and distinct requester, PO author, original approver and closure approver.
- [x] Prevent closure while delivery verifications or supplier invoices remain pending; terminal closure blocks new purchase receipts while strictly matched late invoices for pre-closure verified deliveries remain payable.
- [x] Retain budget for verified received goods/services and posted supplier liability, even after billing credit notes; release only unsupported undelivered balance.
- [x] Immutable original PO authorization, separately constrained released value, retained commitment and detailed closure decision snapshots.
- [x] Live branch budget reporting and purchasing workspace show original, retained and released PO values without double-counting supplier invoice accruals.
- [ ] Signed evidence file upload, physical inventory returns, PO variation/carry-forward and exceptional correction with dual accounting review.
- [ ] Supplier payments and bank reconciliation, independent UAT and production security signoff.

## Supplier payment instruction and AP allocation controls

- [x] Multi-invoice, same-supplier and same-branch payment plans tied to posted AP and independently approved by HQ.
- [x] Source-PO-serialized invoice capacity checks protect against two concurrent approvals overscheduling the same payable.
- [x] Source supplier credits invalidate only the payment instructions that have become overallocated; preserve the source credit and accrual journals.
- [x] Finance-only, responsive payment-plans UI with pending/approved/rejected/cancelled/requires-review states and explicit NOT PAID disclosure.
- [x] Preserve factual supplier-payables ageing and prohibit bank/ledger paid status until independently evidenced settlement.
- [ ] Real external bank/MoMo transaction reference matching, statement import, balanced cash/AP journal posting, and payment reconciliation under separate independent controls.
- [ ] Evidence attachment storage and tamper-evident audit verification for authorized payments.

## Manual bank statement evidence for approved supplier settlements

- [x] Private, original CSV evidence import with SHA-256, strict date/amount/header validation, 256 KiB / 100-row limits and transaction de-duplication.
- [x] Exact outgoing bank debit match to independently approved supplier instructions, with original branch, supplier, amount and remittance reference validation.
- [x] Independent HQ reconciliation approval, source-linked **bank credit / AP debit** journal and date/period controls.
- [x] Unpaid AP ageing includes only posted supplier credits and independently manually statement-reconciled, journal-posted supplier payments.
- [x] Settlement idempotency, cross-tenant controls, approval conflicts, credit-after-payment protection and journal reversal safeguards.
- [x] Finance-only, mobile-responsive evidence import and reconciliation screen with clear manual-source disclaimers.
- [ ] Bank-origin authenticated data feed / digitally signed bank export, encrypted-at-rest evidence, matching to bank balance and statement completeness, supplier bank ownership controls.
- [ ] Audited source-linked bank reversal, chargeback, supplier refund or overpayment-recovery processes.
- [ ] Comprehensive production treasury acceptance, bank-specific UAT and security audit.

## Source-linked supplier bank return / full chargeback controls

- [x] Imported bank-credit proof with exact original debit matching, same branch/account, amount and chronological safeguards.
- [x] Independent HQ reviewer separate from originating settlement poster, bank-credit importer and return submitter.
- [x] Source-linked full or partial bank-return journal that restores only the original supplier invoice liability amounts, while preserving original and correcting journal history.
- [x] Time-based unpaid AP ageing, original invoice values, payment-plan capacity and user-facing returned-payment indicators.
- [x] Immutable source audit entries, explicit rejected attempts, active-reference uniqueness and posting idempotence.
- [x] Finance-only responsive return-request, review and register UI.
- [x] Sequential partial bank returns with per-invoice original allocation, independently confirmed credit evidence, as-of AP ageing, payment-plan capacity and over-return protection.
- [x] Bank fees sourced to a separate bank debit and expense journal with independent review (see `docs/supplier-bank-fees.md`).
- [x] Source-linked partial/full fee reimbursements with separate bank credits, independent review and original expense-account correction.
- [ ] Disputed chargeback fee splits, multi-currency, supplier overpayment recovery and separate supplier refunds.
- [ ] Bank API authentication, original-statement source identity verification, encrypted evidence, production-grade treasury UAT.

## Encryption and at-rest bank statement integrity

- [x] Original bank CSV encrypted before PostgreSQL write with random-nonce AES-256-GCM and associated source/account/tenant metadata.
- [x] Production keyring separate from Git and DB, with active-key rotation and historical encrypted-key reads; missing/wrong keys fail closed.
- [x] Strict no-plaintext fallback in independent supplier payment or return posting.
- [x] Original SHA-256 verified on decrypt and every imported statement row reconciled against immutable encrypted source before posting.
- [x] Backup-first dry-run/explicit-apply evidence migration and key-rotation administration command with no plaintext or keys logged.
- [ ] External secrets KMS/HSM, tamper-evident separately managed backups, verified bank-origin data, account ownership, operational disaster-recovery key escrow.

## Separately evidenced bank charges and transfer fees

- [x] Source-linked, original-bank-reference-specific fee debit evidence; same tenant, branch, bank asset and imported statement integrity.
- [x] A new independent HQ approval, distinct from request submitter, importer and original supplier-settlement posting officer.
- [x] Post exactly **bank charge expense debit / bank asset credit** without changing supplier AP, invoice allocations, payment-plan amounts or returned payment balances.
- [x] Add optional `5700 Bank charges and transfer fees` to tenant-safe starter chart of accounts and mobile-friendly bank-charge review in the finance workspace.
- [x] Dedicated read-only audit registry, posted fee journal generic-reversal prevention, idempotent confirmations and database uniqueness for active/confirmed source bank debits.
- [x] Independently reviewed original bank fee refunds (see `docs/supplier-bank-fee-refunds.md`).
- [ ] Authenticated bank data, certified bank account ownership, disputed/over-large charges, tax treatments, cross-bank adjustment evidence and external key escrow.

## Bank statement coverage and operational exception intelligence

- [x] Read-only, tenant and branch-scoped bank import coverage across supplier payouts, returned transfers, bank charges and charge refunds.
- [x] Separate posted, pending, unclassified, aged-unclassified, evidence-integrity alert and active-claim conflict states.
- [x] Per-source AES-256-GCM file verification, all-row comparison and source-to-bank-cash-GL double-entry checks on every report.
- [x] Exact filtered-period debit/credit aggregates, bank account breakdown, 100-row default pagination, and CSV exports with spreadsheet formula sanitization.
- [x] Responsive bank reconciliation dashboard with filter controls and explicit *manual bank CSV—not bank-authenticated* disclaimers.
- [ ] External bank transaction completeness assurance, certified statement-period gaps, bank balance tie-out, bank ownership validation and independent production treasury UAT.

## Security officer self-service attendance (November 2026)

- [x] Authenticated staff can view their own assigned duty roster and self-report check-in or check-out using a server-generated timestamp.
- [x] Check-in opens 60 minutes before the assigned shift, closes at scheduled end, and marks arrivals more than 15 minutes late.
- [x] Check-out is allowed after a recorded check-in, until 12 hours after scheduled duty end. Repeated or invalid actions are rejected rather than rewriting original timestamps.
- [x] Own-assignment permissions and current branch/company grants are rechecked inside a transaction; separate officers cannot change each other's attendance. Audit events preserve original action type and timestamp.
- [x] Mobile-responsive duty cards and desktop check-in/out controls; human confirmation before submitting.
- [x] Read-only, branch/HQ permission-scoped supervisor watchlist for ended duty with unconfirmed check-in or overdue check-out after the 12-hour window; 7/30-day filters, exact totals, pagination and pending-correction flag. This does not certify absence or initiate payroll/disciplinary action.
- [x] Branch/site duty coverage summary with disjoint recorded attendance categories, accurate scoping, 4-column desktop KPI cards, 7/30-day windows, and paginated site comparisons; read-only, not physical-presence verification.
- [x] Independently reviewed supervisor attendance corrections with immutable audit and blocked stale approvals; stale requests can be rejected without overwriting newer attendance.
- [ ] **Not yet implemented:** GPS-based post verification, guard tour QR/NFC check points, offline-first synchronization, biometric verification, geofencing, proof-of-presence, device integrity checks, abuse/rate limiting beyond existing API defaults.
- The attendance action is **self-attested**, not proof of presence at a security post. This should not be used as the sole source for statutory payroll or disciplinary decisions.

## Branch patrol planning and checkpoint inspection — initial deployment (2026-11-22)

- [x] Separate per-company/per-branch patrol routes, attached to a security site; ordered checkpoint registration with server-generated random 12-character hex code.
- [x] Checkpoint codes stored with Django password hashing and shown only at issuance or explicit manager rotation; old codes invalidated on rotation. Codes and hashes are never in normal GET responses or audit logs.
- [x] Branch operations and supervisors can schedule time-windowed patrols only for active, login-enabled, suitably granted, site-deployed guards or field supervisors.
- [x] Officer-only assigned patrol start, ordered checkpoint code entry, exception notes and completion with server-side time-window checks and audit events.
- [x] Duplicate checkpoint/completion prevention, database row locks, 30 attempts per hour per authenticated user for checkpoint entry, rejected-code audit, and cross-company/branch/officer authorization tests.
- [x] Mobile-first patrol cards, operational progress, supervisor exception visibility and issued-code copying. Management filters stay confined to authorized company/branch.
- [ ] **Not yet built:** camera-based QR/NFC scanning, geofenced/GPS or independent physical presence attestation, officer offline capture/sync, missed-round escalations, automatic control-room alerts, photographic evidence, signed immutable field observations, exception acknowledgment and shift-to-patrol SLAs.
- **Limit:** A correct static checkpoint code demonstrates knowledge of a label. It can be copied and shared; it is not reliable proof the guard was physically at the post. Do not use it alone for regulatory compliance, disciplinary actions or payroll.

## Patrol exception monitoring, supervisor decisions and control-room escalation (2026-11-23)

- [x] New persistent, idempotent exception register for missed patrol starts, overdue/unfinished patrols and officer-flagged checkpoint visits.
- [x] Flagged checkpoint observations open an exception immediately in the same transaction as the verified code visit.
- [x] Scheduled, read-only-to-patrol-history scanner detects rounds not started 15 minutes after the scheduled end, and in-progress rounds still unfinished two hours after the end. Scans the latest 30 days in bounded batches, creating alerts without rewriting original rounds or reopening resolved reviews.
- [x] Separate supervisor inbox with branch/company-scoped access and active/all status filter; explicit acknowledgment, resolution, audit trail and written rationale.
- [x] Escalation requires an explicit supervisor action and creates exactly one site/branch/company-linked formal incident, preserving the exception source. No external dispatch is initiated.
- [x] Officer cannot review/escalate their own patrol exception; sibling-branch and revoked-grant isolation tested.
- [ ] Future: real SMS/email/push notification delivery, SLA-specific thresholds, control-room assignment and dispatch workflows, automatic attendance reconciliation, authenticated presence verification and immutable signed evidentiary attachments.
- Alerts are generated from database schedules and officer-entered observations, **not verified patrol geolocation**. A correct checkpoint code alone is not proof of physical presence. The scanner is scheduled every 5 minutes after deployment; no claim of real-time instant detection for missed starts.
- Service definitions are versioned at `deploy/icommand360-patrol-exceptions.{service,timer}`; service runs as `lightworld`, uses the existing private API environment file, and must be explicitly installed/enabled on authorized deployments.

## Control-room incident coordination and response timeline (November 2026)

- [x] Branch/tenant-aware control-room intake from already logged unresolved security incidents, including formally escalated patrol exceptions. One case per source incident; source incident history is retained.
- [x] Explicit queued -> acknowledged -> assigned -> responding -> contained -> closed lifecycle with written reasons, time stamps, and a persisted append-only-by-API event timeline.
- [x] Assign only active control-room operators or field supervisors belonging to the same operating branch and company. Digital assignment does not confirm the responder received a message, accepted the duty, or arrived at the scene.
- [x] Open queue, active filters, consolidated HQ visibility, branch manager isolation, role restrictions, revocation checks, and duplicate protection.
- [x] Mobile-friendly supervisor response board with incident intake, actionable stage transitions, annotations, assigned responder selection, and event timeline.
- [x] PostgreSQL row locks on case transitions, case lifecycle regression tests and audit events for every change. Control-room case closure deliberately does **not** close the separate original incident; incident closure requires its own review.
- [ ] No live external emergency dispatch, SMS/push/email delivery, CCTV camera controls, radio integrations, proof of responder arrival, client notifications, SLA paging, GIS map of responders, reliable offline capture, or regulatory security certification yet.
- The current module is **digital coordination only**; do not interpret a status marked "responding" as third-party or emergency-service dispatch confirmation.


## Control-room SLA engine and private notification inbox (2026-11-24)

- [x] Per-branch, per-incident-severity SLA targets for acknowledgment and starting response. Defaults are initial examples, not contract-certified thresholds: critical 5/15 minutes, high 10/30, medium 20/60, low 30/120. Branch managers or HQ may override targets for future cases.
- [x] Snapshot of both deadlines when each case opens. Changing policy cannot retroactively alter existing case commitments; legacy cases without snapshots are populated once during first scan using the then-current branch policy.
- [x] Durable, idempotent deadline breaches for missed acknowledgment and missing response start. Recorded action times preserve late breaches even if a five-minute scheduled scan was delayed. Breaches remain in history after their condition clears.
- [x] Internal-only alerts visible to scoped branch and HQ management. Optional audited alert acknowledgment does not mark the incident as responded, contained, or dispatched.
- [x] Private in-app notification inbox for assigned login-enabled responders, and branch/HQ managers for breached deadlines. Dynamic permission re-check hides messages on grant revocation or branch transfer. Marking a message read does not acknowledge an incident.
- [x] Mobile-friendly alert board and personal notice inbox; browser refresh every 60 seconds only while the relevant page is open. No native push or background mobile delivery.
- [x] Scheduled idempotent five-minute server scan using scan_control_room_slas --days 30; timer definitions are under deploy/icommand360-controlroom-sla.* and must be explicitly enabled on each authorized environment.
- [ ] No SMS, email, web push, vendor dispatch or emergency hotline integration, certified acknowledgment/response SLA or verified responder arrival. The recorded response represents internal coordination only. Site CCTV and patrol GPS are not verified by this feature.


## Responder acknowledgment and reassignment routing (2026-11-24)

- [x] Assigned response supervisors and control-room operators now need an active linked login and branch-scoped security grant before they can receive an assignment.
- [x] A separately authenticated responder must explicitly **accept or decline** each assignment, with a required written note, timestamp, assignment generation and audit event. This is digital acceptance only, not verification of arrival or actual dispatch.
- [x] Initial illustrative responder-decision windows: critical 3 minutes, high 5, medium 10, low 15. Every assignment snapshots its own acceptance deadline.
- [x] Manager action "response underway" is now blocked until the assigned responder accepts the current generation; cases issued before this update may be reissued for explicit acknowledgment.
- [x] Declined and unanswered assignments create one persistent escalation per generation, notifying currently authorized branch/HQ managers via the in-app inbox; the existing five-minute control-room SLA timer also scans unanswered assignments.
- [x] Supervisors may reassign to a different authorized, login-enabled responder with a mandatory note; the previous escalation is retained and closed, and a new generation receives a separate inbox task. Repeat decisions, stale generations, inactive users, revoked access and cross-branch actions are rejected.
- [x] Mobile-friendly "My responder assignments" cards are visible in the existing My response alerts workspace, with accept/decline and private audit notes.
- [x] Opt-in demo-only Accra Response Supervisor persona, provisioned explicitly against the fictional demonstration company and employee; no real Cedar tenant information is edited.
- [ ] No SMS, email, native push, radio/dispatch integrations, actual attendance proof, GIS location proof, or automatic emergency-service escalation. Internal assignment acceptance is not legal confirmation of deployment.


## Branch-level responder reassignment review queue (2026-11-24)

- [x] Persistent branch/HQ escalation queue for declined and unanswered responder assignments. Only company-wide or authorized branch managers can view the queue. Other branches and ordinary guards cannot inspect the reasons or case metadata.
- [x] Per-generation escalation review acknowledgment with mandatory explanatory note, recorded reviewer/timestamp and a separate immutable AuditEvent. The assigned responder is prohibited from approving their own escalation.
- [x] Acknowledging a review **does not** clear the escalation, assign a new responder, start incident response, or initiate external dispatch.
- [x] Escalations are automatically marked cleared only when a manager explicitly assigns a qualified replacement. Historical records retain their original reason and acknowledgment information.
- [x] Responsive control-room management queue with outstanding counts, active/history filter, review note form, branch/site detail and 60-second visibility-aware refresh.
- [x] Regression coverage for branch isolation, revocation, self-review prohibition, duplicate acknowledgment, reassign archival behavior and input validation.
- [ ] HQ escalation tiers by a second deadline, case-level escalation action routing, browser push delivery, SMS/phone dispatch, verified receipt or physical responder arrival remain unimplemented.
- [ ] Shared VPS is near 90% disk utilization; audit confirmed 33 GB free and ~1.2 GB system-wide logs. Do not delete shared rotated logs or other applications' backups without a coordinated retention policy. Storage cleanup is a separate maintenance task, not part of this code deployment.


## Second-level Head Office reassignment escalation (2026-11-24)

- [x] Every responder-declined or unanswered assignment now receives a fixed second-level HQ follow-up deadline at initial escalation creation.
- [x] Initial example targets after unresolved branch escalation: critical 5 minutes, high 10 minutes, medium 20 minutes, low 30 minutes. These are not contractual or certified SLAs, and must be reviewed before production security operations.
- [x] The existing five-minute internal scanner detects open, unresolved escalations even if a branch supervisor has acknowledged the review; acknowledgment alone does not stop the follow-up timer.
- [x] One-time scoped HQ inbox notifications go only to active company-wide admin/executive/operations grant holders. Branch-only, unrelated-company and inactive users are excluded, and read access re-checks current permissions.
- [x] The escalation retains hq_due_at, hq_escalated_at, and number of eligible in-app recipients, even when no authorized HQ user exists; audit logs record each escalation. Existing records without a deadline are computed from their original creation time.
- [x] Actual branch reassignment clears the underlying escalation, retaining its complete history. Scanner uses case-first PostgreSQL row locks to avoid race conditions with reassignment.
- [x] Supervisor queue now displays HQ follow-up status, due time, event time and recipient count, with mobile-responsive styling and one-minute foreground refresh.
- [ ] No SMS, native push, radio, external emergency-service dispatch, physical arrival verification, or general guaranteed message delivery. A user must open the iCommand360 inbox to read internal notifications.


## Priority backup responder rosters for branches and security sites (2026-11-24)

- [x] Authorized branch/HQ managers can configure up to 10 prioritized backup responders per branch or individual client site, via the responsive control-room Backup responder coverage editor.
- [x] Manager actions require a 10-700-character audit explanation for creating, reprioritizing, or deactivating a roster entry. Active priority and employee duplication are protected by database constraints (including for branch-level null site scopes).
- [x] Case assignment/reassignment now requests eligible candidates for the actual incident, ranks site-specific backups before branch-wide fallbacks, and displays other eligible supervisors/operators after designated backups. The existing assignee is excluded on reassignment.
- [x] Recommendations exclude suspended/inactive employees, revoked/inactive users and missing branch-scoped authorizations at query time; saved roster entries may be shown as currently ineligible for review.
- [x] Tenancy and branch isolation enforced on roster creation, listing, deactivation, options and case-specific recommendations, including head-office branch selection.
- [x] Only managers can initiate assignments, and the nominated responder must separately accept. Roster membership **does not certify on-duty presence, travel readiness, mobile device reachability, receipt of a notification, or physical dispatch**.
- [ ] Automated backup promotion, shift-roster availability verification, GPS location/ETA, biometric/geofenced attendance, external SMS/email/native push, and emergency dispatch are not implemented; do not infer them from rankings.


## Private incident evidence, independent review, and CCTV references (2026-11-24)

- [x] Each tenant- and branch-scoped control-room case has a private evidence vault with photo (JPEG/PNG/WebP), PDF document, and CCTV recorder-reference entries.
- [x] Files are stored outside public media/static routing in an app-private, ignored directory with mode-0600 file permissions. Attachment downloads go through a session-authenticated API that checks current organisation/branch management grants each time. User-provided file paths and remote CCTV URLs are never followed.
- [x] File intake validates content magic bytes against the extension, restricts individual uploads to 8 MiB, limits each case to 40 evidence records, and applies a 512 MiB application-wide private-evidence quota. Uploads pause when free disk space is dangerously low; server-generated storage names avoid path traversal.
- [x] Intake records a SHA-256 checksum; downloads and positive review decisions re-check the stored bytes against the intake digest using one private file handle. An integrity mismatch blocks download and approval. Original filename is sanitized.
- [x] Append-only API: no edit or delete endpoints. Independent verification/rejection requires a different authorized account plus a mandatory review note; the verdict cannot be changed from the API. Rejected attachments remain available to authorized auditors.
- [x] Submission, independent review, and each successful protected download produce role- and organisation-scoped AuditEvents. These are application audit logs, not cryptographically tamper-proof WORM records.
- [x] CCTV references capture recorder/camera identifier, clip reference and recorded timestamp without contacting an NVR, connecting to a live stream, or storing passwords. A reviewer may assess the reference metadata; this is not verification of actual footage.
- [x] Case-level responsive evidence panel supports automatic refresh after upload/review, complete pending/verified/rejected history, SHA digest display, and protected downloads.
- [x] Added isolated tests for privacy, permissions, revoked access, reviewer separation, file spoofing, limits, SHA mismatch, symlink rejection and CCTV reference validation.
- [ ] Antivirus scanning, metadata redaction/EXIF review, encrypted object storage, retention/hold policy, forensic WORM chain-of-custody certification, large video storage, native NVR/CCTV ingestion and preview playback remain out of scope. Do not upload genuine sensitive production evidence until these risks are operationally reviewed and a suitable data retention policy is agreed.

- [ ] **Backup and recovery caveat:** PostgreSQL dumps contain evidence metadata and SHA digests, not the private attachment bytes. Off-server encrypted evidence-file backups and a tested joint database+file restoration procedure are required before accepting sensitive client evidence for production use.


## Malware quarantine, Head Office legal holds, retention reviews (2026-11-24)

- [x] File evidence records explicit malware-scan status (unscanned, clean, infected, error); recorder references are not_applicable. Pre-existing file attachments migrate as unscanned and remain quarantined until a real scanner reports clean. A prior human review or checksum does not replace antivirus screening.
- [x] Only locally configured ClamAV INSTREAM Unix-socket scans can mark a file clean. Missing scanner, timeout, malformed reply, or malware detection never authorizes access. No arbitrary remote scanner endpoints.
- [x] Downloads and independent positive verification reject quarantined files. A prior review cannot bypass malware quarantine. Suspicious files can still be independently rejected. Portal shows status and hides forbidden downloads.
- [x] Real-client file uploads fail closed without an installed/configured scanner. Demo synthetic file uploads may be recorded but stay quarantined. CCTV recorder reference metadata remains available without scanning.
- [x] Run python manage.py scan_incident_evidence for a read-only count; --apply requires a configured local scanner socket, checks stored checksum, updates scan verdict, and audits each attempt. No evidence is deleted.
- [x] Company-wide admin/executive grants can place/release evidence legal holds or set/clear a future retention REVIEW date with a written reason. Revoked users, branch managers and other tenants are denied custody changes. Actions are audited.
- [x] Neither retention-review dates nor releasing a hold deletes, modifies, distributes or exports files; there is no deletion endpoint. Real customers must establish their own contractual/legal retention periods.
- [ ] The shared VPS has no installed ClamAV daemon or socket. NO real evidence is malware-scanned today; no attachments may be released until actual scanning succeeds. Example configuration IC_EVIDENCE_CLAMD_SOCKET=/run/clamav/clamd.ctl only after it exists and the service user can connect.
- [ ] Sanitized image previews, EXIF redaction, encrypted offsite evidence backups, tested file+database recovery, automated retention notification, WORM storage and actual CCTV integrations remain unfinished. No forensic certification is claimed.

## Custom confirmation dialogs across iCommand360 (2026-11-24)

- [x] Replace all native browser `window.confirm`, `confirm`, `window.alert` and `window.prompt` calls in the web portal with a branded, responsive, accessible confirmation experience.
- [x] Root client-side `ConfirmationProvider` and `useConfirmAction` provide one consistent yes/no Promise API for branch permission removal, manager invitation revocation, supplier disable/reactivation, starter-account installation, patrol checkpoint-code rotation, patrol start/finish, patrol exception escalation, responder assignment decline and self-reported duty check-in/out.
- [x] Control-room case intake, responder start and final coordination closure receive additional explicit context (incident reference/title, branch and original audit note) before confirming. These actions retain original backend authorization and audit-history endpoints; no new dispatch or notification is implied.
- [x] The shared dialog supplies accessible title/description, initial cancel-button focus, keyboard Tab focus loop, Escape-to-cancel, responsive safe-area padding, and branded warning/danger variants. Control-room dialogs remain open/disabled during submission and show API errors in-place; app-wide confirmations close before the original action executes, and the respective module displays its existing API feedback.
- [x] Cancelling does not send an API mutation request. After confirmed mutation, existing automatic data refresh and success/error state remain.
- [ ] Next: investigate a browser end-to-end integration suite to validate keyboard focus and cancel-versus-confirm requests with authenticated test users. Current browser testing is responsive CSS/DOM verification and production build, not a full assistive-technology audit.

## Encrypted incident evidence backup and restore validation (2026-11-24)

- [x] New strict read-only custody inventory command `python manage.py audit_incident_evidence` SHA-256 checks EVERY registered attachment, ensures private permissions, verifies no orphan/extra file or symlink, and exports a deterministic sensitive inventory for an encrypted backup. If any item fails, no backup may be marked verified.
- [x] Fixed evidence storage permissions at EVERY level: `private-evidence/`, organization, branch and case folders are now **0700** and individual files **0600**. Previously created demonstration folders were also corrected without touching file contents.
- [x] Root-owned installed backup wrapper `/usr/local/libexec/icommand360/evidence-backup.sh` runs app code and loads app-owned `.env` ONLY as the unprivileged lightworld account; no root command execution from the writable Git checkout. PostgreSQL backup helper uses environment variables so database credentials never appear in `pg_dump` command-line arguments.
- [x] Encrypted, deduplicated restic snapshot includes a custom-format PostgreSQL database dump, sensitive manifest and all private attachment bytes. No application source, `.env` or API keys are included.
- [x] Every backup must decrypt/restore into a temporary protected directory, verify `pg_restore --list` contains the incident evidence table, compare database dump SHA-256 and every restored attachment SHA-256 against the encrypted manifest, and ensure no missing/extra attachments. Temporary unencrypted working files are root-owned, mode 0600/0700 and removed after validation.
- [x] Backups do not delete evidence, drop legal-hold files or automatically prune old snapshots. Memory/CPU/IO-limited dedicated daily systemd timer is included.
- [ ] Encrypted **local snapshots do NOT protect against VPS loss**. No authorized off-server repository or separately escrowed backup key has been configured yet, so a genuine disaster recovery posture remains INCOMPLETE.
- [ ] ClamAV is not installed and no malware-clean verdict can be produced. Real-client file intake and quarantined downloads remain disabled. Scanner enablement and independent offsite backup configuration must precede real-client custody readiness.

## Local malware scan integration (2026-11-25)

- [x] Installed AlmaLinux/EPEL ClamAV 1.4.6 and freshclam; initial definitions successfully downloaded and verified. This supersedes earlier entries stating no scanner was installed.
- [x] Added a dedicated systemd scanner on a group-limited Unix socket, max 2.4 GB memory and 50% CPU, with no public network listener.
- [x] Scanner updates via its own persistent daily signature timer; outdated (>72h), invalid or missing daily definitions fail closed.
- [x] Actual private-socket tests: benign file returned CLEAN and standard in-memory EICAR fixture returned INFECTED; no evidence was persisted during the test.
- [x] A new management command `check_incident_evidence_scanner` performs both tests and errors if either verdict is unsafe.
- [ ] Off-server encrypted evidence repository, independently escrowed encryption key, malware-engine updates, full restore DR exercises and OEM CCTV integration remain release gates.
- [x] Decoupled actual antivirus health from real-customer upload authorization. The independent `IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS` flag defaults OFF pending authorized offsite evidence recovery and data-protection sign-off. `cctv_reference` metadata remains permitted.

## Verified offsite evidence recovery integration (2026-11-25)

- [x] Local backup now emits a root-only verified snapshot receipt after successful encrypted restore and all evidence/DB SHA-256 checks; temporary files cleaned.
- [x] Added an independent remote restic copier using separate encryption passwords and configured SFTP/TLS cloud destinations only. Remote data must be downloaded and fully reverified before an offsite success receipt exists.
- [x] Added strict SFTP SSH host-key pinning + dedicated SSH identity, secure owner/mode checks, fail-closed destination validation, exact snapshot matching, stale snapshot guard and remote restore verification.
- [x] Synthetic separate-password repository copy, encrypted download, restore and checksum comparison passed without transferring customer evidence or creating permanent redundant directories.
- [x] Protected root-owned offsite code and systemd service/timer installed; 9 pure safety tests passed. The offsite timer is deliberately DISABLED.
- [ ] A real approved independent storage destination, distinct offsite encryption password + independently held recovery-key escrow, and a separate-machine restore drill are still REQUIRED before offsite disaster recovery may be claimed. No evidence has been sent off-VPS.

## Independent-machine backup recovery validation kit (2026-11-25)

- [x] Added a portable, read-only Linux recovery drill script and runbook for an explicitly selected remote restic snapshot. It requires root-owned scratch and password files, pinned SFTP key material and approved TLS-only remote providers.
- [x] The drill rejects the originating backup hostname and local file repositories, verifies exact vault staging paths, decrypts into 0700 scratch, validates the full PostgreSQL dump by streaming through pg_restore to /dev/null, verifies every attachment SHA-256, and removes plaintext afterward.
- [x] 10 independent-drill safety tests passed; 9 previous offsite-copy tests passed. A read-only local test against the existing encrypted DEMO snapshot restored and verified 2 files, fully streamed the database archive and left no plaintext. A deliberately tampered restored demo attachment was rejected and cleaned without modifying originals.
- [ ] Separate-machine testing has NOT happened. Offsite remote destination, independent escrow and legally approved custody/retention are still required before real-client evidence intake or DR certification.

## Platform resilience monitoring console (2026-11-25)

- [x] Root-installed, read-only systemd collector every 15 minutes produces an atomic 0640/0750 root:lightworld redacted report under /run; no secrets, incident metadata, snapshot identifiers, raw logs or account data.
- [x] Platform-superuser-only API endpoint and responsive portal workspace display local backup snapshot freshness, ClamAV health/signature updates, offsite certification gap and disk pressure; tenant HQ and branch staff are denied.
- [x] Endpoint rejects missing/stale (>25m), symlinked, unsafe-permission or malformed reports; no-store caching, nested key allowlists and conditional dashboard polling.
- [x] Live collector check: encrypted local backup and scanner healthy; offsite not configured; VPS disk space warning.
- [ ] Out-of-band failure notifications need an approved recipient/channel, and independent off-VPS recovery is not yet configured; retain real-client evidence file intake gate OFF.

## In-app resilience action queue and safe disk audit (2026-11-25)

- [x] Added immutable generated, bounded platform-only actions for backup failures, malware-scanner faults, disk capacity pressure and missing independent offsite certification. Only signed-in platform superusers can view; API projects fixed fields and rejects unrecognized alert codes. No external notification is claimed.
- [x] Removed ~403 MB regenerable iCommand360 Next.js webpack build cache after checking no build was active. The deployed build remained intact and portal and API returned HTTP 200. Shared VPS application folders, logs, DB, evidence, legal holds and encrypted backups were not deleted.
- [ ] Shared VPS remains >85% full; coordinated cross-project capacity review and approved disaster recovery destination are still pending.
## Head Office evidence retention review inbox (2026-11-25)

- [x] Added a tenant-scoped, Head Office-only read-only review queue under Security control room. It groups due/overdue items, next 30 days, legal holds (including holds without a review date), and all scheduled/held records across the selected organization and branch.
- [x] The API returns only bounded schedule and case metadata. It never returns private attachment bytes, storage keys, checksums, source camera details, or custody reasons; it uses pagination, strict authorization and no-store caching.
- [x] Authorized Head Office staff can open an existing incident evidence panel and update custody through the existing audited actions. Successful changes refresh the review queue immediately.
- [x] Added integration tests for date boundaries, legal-hold visibility, tenant and branch isolation, invalid inputs, paging, non-disclosure and lack of mutation.
- [ ] Contractual retention policies, independently authorized disposal, external notifications and forensic certification require future separate approvals. The queue never deletes or automatically releases evidence.

## Independently audited manual retention review completion (2026-11-25)

- [x] Head Office can record a manual retention review, its responsible reviewer and reason, and a mandatory future follow-up review date.
- [x] The reviewer must be separate from the original evidence submitter. A repeated same-day manual review is blocked. Active Head Office permissions, company isolation and database row locking are enforced.
- [x] The evidence review operation and append-only AuditEvent are atomic. Any active legal hold, file bytes and original content verification state are preserved.
- [x] The incident evidence interface displays private last-review provenance; the company-wide review inbox displays only its timestamp and never private review notes.
- [ ] This is not approval to destroy evidence, lift holds or certify legal retention. External legal disposition, secure storage and independent disaster recovery remain separate work.

## Independent supervisor-reviewed attendance corrections (2026-11-25)

- [x] Officer-initiated attendance correction requests with original/proposed
  duty snapshots, strict timestamp bounds, one pending request per assignment,
  and branch-scoped account authorization.
- [x] Independent supervisor/operations/HR/Admin/Head Office approval and
  rejection with original-value optimistic conflict protection and AuditEvent
  before/after changes, without payroll auto-posting.
- [x] Portal request form from My shifts and management approval queue.
- [ ] Production migration, tagged GitHub release, mobile/browser acceptance
  test and guarded rollout (must be verified separately before claiming live).
- [ ] GPS/biometric signed site presence, independent officer witness evidence,
  shift-to-payroll adjustments and labor-policy approval require separately
  specified privacy/legal controls.

## Three-party guard shift handover: proposed release (2026-11-26)

- [x] Outgoing guard can declare a handover only for their own active,
  branch-authorized assignment, matched to an incoming officer rostered to
  the *same security site* within six hours of the changeover.
- [x] Immutable-at-creation unresolved site incident snapshot and itemized
  equipment declaration. Neither is a verified count, proof of custody or
  a substitute for a live incident register.
- [x] Authenticated incoming officer can acknowledge or dispute with a
  written explanation; only a different, independently authorized branch
  manager may approve or reject the acknowledged handover.
- [x] Every initiation and decision has a tenant-bound audit record.
  No automatic attendance update, incident closure, ledger transaction,
  payroll movement, client notification or physical verification.
- [x] Separate responsive People → Shift handovers workspace with duty
  selection, equipment declaration, status filtering, and signed decisions.
- [ ] Production additive migration 0032 and tagged GitHub runtime release
  after CI checks, audited encrypted backup and recovery preflight.
- [ ] Genuine GPS/NFC/biometric verification, certified equipment inventory,
  immutable third-party signatures, dual mobile offline acknowledgment,
  custody return/charge policies and sensitive evidence handling.

## Handover authorization and illustrative follow-up (implementation batch 2026-11-26)

- [ ] Independent check: revoked guard/branch access, staff transfer and inactive employment must hide archived handover text, incident snapshots and declared equipment from former participants, without hiding an active manager's authorized branch history.
- [ ] Initial illustrative internal follow-up timing: incoming receiver 30 minutes after the later of handover creation or incoming shift start; independent supervisor 2 hours after actual receiver acknowledgment.
- [ ] Overdue counts and filtered review queues must be computed on read, avoid writes, use exact current company/branch scope and never mark physical absence or inventory custody automatically.
- [ ] GitHub source + tagged CI, package SHA receipt, isolated PostgreSQL/browser tests, controlled rehearsal and deployment must pass before checking these off as production ready.

## Scoped handover decision history — development increment

- [ ] For currently authorized incoming/outgoing officers or same-company/branch managers only, expose a minimal, read-only three-stage activity history: submission, incoming officer acknowledgment/dispute, independent supervisor decision.
- [ ] Identity, event order and server timestamp derived from existing AuditEvent rows without rewriting or generating a new event. Do not expose raw sensitive AuditEvent.changes JSON (equipment manifest, incident snapshot, notes).
- [ ] On-demand mobile-friendly timeline, closed when current scope or current page changes. Do not confuse in-app audit logs with cryptographic WORM records or legally qualified signatures.
- [ ] Separate negative tests for revoked guard, former employee, inactive user, site-scoped nonmanager and sibling branch. Require tagged CI and production safety rehearsal before marking live.

## Privacy-minimized handover register export — batch preparation

- [ ] Authorized branch/HQ managers can download the last 7 or 30 days of their own branch's handover status metadata, capped at 1,000 rows. Guard, site-only and unrelated-company users cannot export.
- [ ] CSV shields cell-leading spreadsheet formulas and strips newlines/tabs. No confidential briefing text, incident snapshots, private evidence data or equipment manifests are exported.
- [ ] Export respects pending/approved/rejected and illustrative overdue filters, includes no-store headers, and performs no write/audit side effect. Full GitHub CI and guarded release are required before claiming live.

## Rejected handover resubmission provenance

- [ ] An independent receiver/supervisor rejection may be followed by a new corrected submission for the same outgoing shift only while the existing original creation window is open.
- [ ] The corrected submission links back to the latest rejected handover via read-only derived reference and audit change. Old rejected records and their original incident/equipment snapshots remain unchanged.
- [ ] A pending or APPROVED handover locks out another submission for the same outgoing duty. Candidate picker excludes those assignments rather than leading officers to guaranteed duplicate errors.
- [ ] Regression tests cover retry lineage, approved duplicate denial, preserved rejection and audit, with GitHub CI and tagged production release required before claiming live.

## Company and branch handover follow-up policies (2026-11-26, proposed v0.4.3)

- [ ] Authorized HQ managers can configure company-wide example receiver and supervisor follow-up targets (1–2880 minutes); branch managers can edit only an authorized active branch override.
- [ ] Effective priority is branch override → company default → built-in 30-minute incoming and 120-minute supervisor illustration. Existing records with no snapshot retain their historic defaults.
- [ ] Every new handover snapshots policy source, both minute limits, and incoming due time; the supervisor due time is stamped on the incoming officer's signed-in acknowledgment. Later policy updates must NEVER mutate old deadlines, original audit events, attendance or payroll.
- [ ] Overdue filtering and totals must respect per-record due times while preserving read-only behavior and branch/HQ isolation. Policy changes require a written reason and audit event, no external SMS/push implied.
- [ ] Explicit additive PostgreSQL 0033 migration, verified encrypted pre-migration backup/recovery, GitHub browser and backend/isolated PostgreSQL tests, tagged runtime/checksum, rehearsed deployment and live checks REQUIRED before confirming production.
