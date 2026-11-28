# iCommand360 continuously executed product backlog

Owner: Lightworld Technologies Ltd. Scope: Ghana-first, configurable multi-company security services ERP.
Purpose: execute linked, independently testable batches without waiting for a fresh conversational "go on".
Last baseline verified: 2026-11-26, recorded production v0.4.2, private repo christianagbotah/icommand360.

## Execution contract

1. Before each batch, inspect deployed release, GitHub main/tag/CI, schema, latest tests and available VPS capacity. Reconcile this backlog against actual committed work; never treat prose as verification.
2. Work through **ready** tasks in dependency order. Implement backend contracts, authorization, frontend UX, negative/failure tests, documentation and browser acceptance when feasible.
3. Commit safely to GitHub, require all independent CI checks, publish an immutable release, validate SHA256, rehearse live compatibility, activate with verified rollback, perform HTTP/service/db smoke tests.
4. After a section is verified, **immediately begin the next ready task in the same active session**. Do not halt purely because a module is done. Work pauses only for a real external dependency or execution/session limits, with exact uncompleted step documented.
5. Shared VPS remains runtime-only: never compile or install development dependencies there. Respect /home/lightworld/SHARED_VPS_DEPLOYMENT_POLICY_20261121.md; do not touch other projects or shared logs without authorization.
6. No invented on-site presence, GPS identity certification, external emergency-service dispatch, bank assurance, electronic signature legal validity, or compliance claim. Mock demo data must be identifiable.
7. No private client footage or unscanned personal evidence in production; independently approved offsite recovery and policy sign-off are still outstanding.

Legend: [x] committed AND CI-verified and deployed, [~] code in progress, [ ] not yet done, [!] blocked by independent approval/third party. A checkmark must not be added based only on intent.

## A. Handover security, accountability and duty continuity

- [x] A01 Fix historical shift handover visibility after officer guard-grant revocation, transfer, or employment deactivation; fail closed on mismatched company and branch. Test sibling branches, stale role, inactive employee and corporate review separately.
- [x] A02 Add explicitly illustrative receiver/supervisor follow-up due times and overdue counts without silently changing handover status, payroll, or staff absence.
- [x] A03 Surface current branch/HQ handover follow-up queue, priority filters and clear due-time labels on responsive mobile/desktop UI, with duplicate-free pagination.
- [x] A04 CI regression for all A01-A03, including database checks, race boundaries, no audit write on read and unauthorized users.
- [x] A05 Immutable handover event history with signed-in-portal acknowledgment provenance; clarify no qualified digital-signature/physical proof.
- [x] A06 Independent supervisor notes on rejected disputed equipment and explicit follow-up handover workflow without overwriting original declarations.
- [x] A07 Handover register by site and shift, date range, counts and authorized export with CSV injection protections.
- [~] A08 Company-configurable illustrative follow-up targets with future-case snapshot and branch override; no accidental retroactive SLA changes.
- [~] A09 Dedicated handover reminder queue via existing internal inbox, idempotent timer and recipient isolation; no external delivery claims.
- [~] A10 Secure handover escalation linking to control-room intake with independent manager decision, no automatic emergency dispatch.
- [~] A11 Officer mobile-friendly handover draft autosave/offline mode with idempotent reconciliation and expiry.
- [~] A12 Device handover kit for radios, keys and equipment reconciliation against approved inventory (not declaration alone).
- [~] A13 End-to-end browser usability acceptance of create/receive/review, pagination, reject/redo, keyboard and mobile layouts. Chromium test covers create/receive/review, reject/correct/reapprove, private audit, export and 390px mobile handover UX; API pagination regression exists, but dedicated browser pagination acceptance merged to main as f167af4; full A13 remains open pending keyboard and release evidence.
- [~] A14 Company/site client-facing approved continuity confirmation, only after contractual privacy and sharing policies agreed.

## B. Security officer attendance and post coverage

- [~] B01 Tie shift handover visibility to fresh guard-grant authorization and active assignment context.
- [~] B02 Supervisor-approved exception closure, evidence references and mandatory rationale without automatic payroll postings.
- [~] B03 Branch coverage quality score separating scheduled, recorded attendance and independently verified presence.
- [~] B04 Approved geofence capture and location retention policy, opt-in mobile permission and anti-spoof risk disclaimers.
- [~] B05 Time-limited QR/NFC post proof with replay protection, site device pairing and independently authenticated verifier.
- [~] B06 Offline-first officer duty/patrol queue with signed client event IDs and server conflict-resolution audit.
- [~] B07 Attendance to payroll reviewed adjustment ledger, legal Ghana labour rules assessment and separate dual approval.
- [~] B08 Exception SLA dashboard and manager internal inbox without unapproved external notification.

## C. Field deployment, patrol and control-room

- [~] C01 Contracted site post matrix with target guard headcounts, shift requirements and vacancy warning.
- [~] C02 Officer availability versus shift roster conflict detector and duty transfer safeguards.
- [~] C03 GPS-free integrity-safe patrol scan audit with revoked codes, attempt throttling and late-round queue.
- [~] C04 Patrol exception-to-control-room escalation triage and scoped origin trace.
- [~] C05 Responder reassignment capacity, on-duty candidate verification and explicit acceptance receipts.
- [~] C06 Client-specific escalation policies and approved dispatch channel adapters with verified delivery acknowledgments.
- [~] C07 Control-room operator daily log and branch shift event chronology with immutable audit.
- [~] C08 Control-room case retrospective reporting on median acknowledgment and response latency, never certify physical arrival.
- [~] C09 Incident severity and escalation duty drills with synthetic demo-only exercises.

## D. Client service, billing and business management

- [~] D01 Client service portal with contractual limited evidence/incident views and explicit consent.
- [~] D02 SLA obligations linked to active security contracts, correct branch, effective dates and audit.
- [~] D03 Scheduled contract invoice and receivable reminders with safe idempotency and human approvals.
- [~] D04 Invoicing revision/credit note chain with payment reconciliation and accounting reversals.
- [~] D05 Guard training, licensing and credential expiry register with document privacy restrictions.
- [~] D06 Recruitment, onboarding, leave, disciplinary case management (legal review), transfers and exit handover.
- [~] D07 Payroll bank and MoMo payouts only after provider approval, disbursement controls and reconciliation.
- [~] D08 Ghana labour and tax statutory reporting policy/UAT, verified by authorized advisor.

## E. Platform quality, reliability and operations

- [~] E01 Consistent accessible hierarchy of navigation groups, narrow theme scrollbar, 4 KPI columns on desktop, responsive mobile.
- [~] E02 Complete branch dashboards, role-specific activity feeds, data drill-down and independent filter UX.
- [~] E03 Standardized UTC server-side timestamps with Ghana display formatting across all workflows.
- [~] E04 Cancellable, retry-safe background jobs, durable idempotency keys and observability without secret leakage.
- [~] E05 Browser acceptance suite for guard/supervisor/HQ/tenant isolation on authentic production-like PostgreSQL.
- [~] E06 Concurrency and load tests for branches with thousands of shifts and patrol observations.
- [~] E07 GitHub-first small checksum releases, automated rollback rehearsal and removable superseded packages.
- [~] E08 Shared VPS disk pressure reduction with explicit recoverability evidence; no deleting other projects.
- [!] E09 Approved remote encrypted evidence backup and independently escrowed decryption recovery keys required.
- [!] E10 Independent-machine disaster-recovery drill and legal client custody/retention approval required.
- [~] E11 Security scan, dependency/SBOM verification, OWASP API negative suite and CSP/reporting hardening.
- [~] E12 Go-live acceptance matrix and demo tenancy separation from sensitive production customer data.

## F. Commercial multi-tenant readiness

- [~] F01 Per-company design tokens, template gallery and consistent native/web presentation.
- [~] F02 Multi-branch configuration, head-office consolidation, and certified independent data boundaries.
- [~] F03 Self-service tenant trials, controlled activation, plan limits and audited invitations.
- [~] F04 Ghana cedi formatting (₵) across all legitimate billing UIs; localization without replacing API currency codes.
- [~] F05 Scalable company billing/subscription support with external payments only after provider approval.
- [~] F06 Dedicated customer onboarding/contract setup checklist, documentation and role guides.

## Batch records

- 2026-11-26: v0.4.1 SHA edc1b2ebbf8ac404a1512a85abd468c95d26c0f2 released after all source/tag GitHub tests, PostgreSQL checks, browser acceptance, checksum-verified rehearsal, activation and live HTTP 200/API auth 403 checks. A01-A05 and A07 completed.
- 2026-11-26: v0.4.2 SHA 92fea85d953583ed71f10668fbcd05d3fcc95cc2 deployed after complete GitHub/postgres/browser tests, tagged checksum runtime, rehearsal and live health. A06 retry provenance and approved-duplicate prevention completed.
- 2026-11-26: Extending isolated Chromium acceptance for manager export, decision timeline, receiver dispute, corrected retry and approval; no production changes from test-only updates.


- 2026-11-26: Source-only browser acceptance expanded in commit 29afc88476f8651833b859228f995840c7385050. GitHub Chromium run 45792882594 passed; additional mobile handover accessibility acceptance added next. No new VPS runtime deployment needed for test-only changes.


- 2026-11-26: A08 implementation underway: additive migration 0033, per-submission immutable follow-up snapshots, company default/branch override editor, manager-authenticated policy endpoint and tests. Requires tagged CI, independently verified encrypted backup, explicit migration and release before completing.

- 2026-11-26: Recovered all 11 modified/untracked A08 files from VPS into private GitHub draft PR #4, byte-for-byte Git blob hash verified at 7de93c2. Fixed company-default source classification (40e3959) and adjusted legacy regression fixtures for persisted deadlines plus inheritance assertions (a7ab768). No VPS changes or deployment. Next: inspect CI, fix failures, guard additive migration 0033, test migration/restore, rehearse exact verified tag; do not reset dirty VPS checkout until divergent source is reconciled. A09 follows A08; offsite custody gates remain closed.

- 2026-11-26: A09 stacked development branch feature/a09-handover-reminders, based on A08 draft head 06afae0. Internal per-recipient reminder model and additive 0034 migration; scanner, scoped inbox and read action, UI, negative tests and runtime-only timer templates. GitHub account CI billing remains blocked; no deployment, schema application or timer activation. A08 must merge and deploy first; then rebase/reconcile A09, validate all CI and separately guard 0034. No external messaging.

- 2026-11-26: A10 stacked draft: existing unresolved briefing incident only, independent reviewer, source-linked intake or reuse of existing active control-room case, no automatic dispatch, no incident creation, no handover/attendance mutation. Additive 0035, responsive request/review queue, regression tests. CI and migration guard pending; A08/A09 must be verified and deployed first. One request per handover/incident; stale cases may be rejected, no re-request of same pair in this increment.

- 2026-11-27: A11 started on feature/a11-offline-handover: additive 0036 per-initiator client UUID uniqueness, exact normalized content replay, current duty permission, candidate scope and regression tests. UI recovery, browser offline acceptance, PostgreSQL concurrency and separate migration guard pending. No deployment.

- A11 UI: opt-in encrypted same-tab autosave (AES-GCM/PBKDF2, separate passphrase, 4-hour expiry); offline open-page editing, explicit reconnect, retry identifier and clear action. No service worker or unattended synchronization. Browser and typecheck acceptance pending.

- 2026-11-27: A12 equipment custody draft: new tenant/site-tagged equipment baseline register, per-item three-party reconciliation, revision lock, immutable report history, one pending transfer constraint, independent approval only on approved handover, mismatch/damage/loss quarantine without custody movement. Additive 0037; tests and UI pending full CI. Repair/recovery and stock quantity workflows remain separate; no forensic physical-custody claim.

- A12 UI and quarantine hardening: scoped tagged equipment baseline register and reconciliation panels, explicit confirmations, matching usable condition + approved handover needed for custody transfer; discrepancies quarantine without inventing a faulty condition, including reported loss after a rejected handover. Recovery/release from quarantine is not yet implemented. No production changes.

- A12 continuation: additive 0038 independent two-manager quarantine recovery and replacement (old tag retired, new tag separately registered, no custody change), scoped equipment history, 25-row searchable/filterable register; runtime and browser acceptance pending. No migration or deployment.

- A13 expanded acceptance draft: restored previously merged main pagination test into stacked feature tree, wired after standard attendance/handover workflow, and added isolated Chromium coverage for keyboard dialog trapping/cancel, mobile draft encryption/unlock/offline, lost-response retry, reminders, escalation request, tagged equipment reporting, register search/pagination/history and sibling scope. Browser test source committed; not run until CI available. Policy/expiry/recovery UI and PostgreSQL concurrency still need coverage.

- A13 checkpoint, 2026-11-27: draft PR #9 commits 8308954, b4c0605 and 7523534 restore prior main pagination source, wire expanded isolated browser acceptance into runner, add real Chromium interactions plus authenticated API checks (mobile/keyboard, encrypted opt-in draft, wrong passphrase, expired envelope, offline/reconnect and lost-response replay, reminder, policy authorization/deadline preservation, escalation, equipment transfer/history/search/pagination, recovery request and independent review). All three changed browser Python files parsed successfully at 7523534; no actual browser, Django or frontend run yet. Actions check 140754699059: budget prevents job start. Live HTTP 200, unchanged runtime 92fea85d, 94% disk, 21G available. Remaining: execute CI, fix real failures, extend scope switch and revocation tests and PostgreSQL concurrency/guarded migration validation, verify each release in dependency order. A14 client-facing confirmation requires approved contractual privacy and sharing policy; no client data publication or real evidence intake before approval.

- 2026-11-28: B01 follow-on security audit adds shared live guard/employee/site/branch authorization for my-shifts, attendance self-attestation, correction history and handover actions; stale revoked claims may be rejected but cannot alter attendance. Role and scope regressions added. CI required; no release. VPS recovered to 70% (96 GiB free) but old project releases and previously preserved dirty A08 checkout still present; cleanup not certified complete.

- B02: existing correction closure extended with exact-duty scoped internal self-attestation audit references, mandatory written rationale, independent manager and no automatic payroll changes. No uploads or external evidence URLs. UI selection and negative tests committed; CI pending.

- B03: read-only ended-duty record completeness and per-branch aggregates, separate scheduled, recorded check-in, complete timestamp, recorded absence and independently verified presence (not measured). Exact scope totals independent of exception filter; responsive UI and no-write regression. Not a physical coverage or contractual SLA score. CI pending.

- E07/A08–A12 release preparation: pinned exact migration blobs 0034–0038 in separate additive helper; require previous schema applied, target exact operations leaf, no unrelated pending migrations, reviewed GitHub artifact/tag, project/shared locks, live health, local backup/restore success and closed evidence intake. Static guard test checks blob pins and backup ordering. These are source-only safeguards, not production schema execution or independent offsite recovery verification. Deploy each schema in its own compatible release; CI required.

- B01/E11 follow-on: global manager scope excludes inactive accounts and malformed cross-organisation branch grants; incoming reminder eligibility also checks employee guard role. Negative test covers imported invalid management grant. No production mutation. Remain on reviewed draft until tests run.

- B06 first slice: signed account/duty/patrol-bound reporting tickets, four-hour capture and 24-hour sync window, UUID idempotency, exact live scope and conflict snapshot, separate supervisor acknowledgment/rejection ledger 0039. Delayed claims never mutate online timestamps, checkpoint visits, payroll or physical proof. Patrol roster/action scope hardened. Browser queue and tests follow; persistent offline storage, checkpoint capture and native sync remain outstanding.

- B06 UI/test slice: open-page memory-only queue, prepare/capture/manual sync and retry, visible expiry/errors, no checkpoint secret persistence, scoped manager review with pagination and explicit confirmation; backend regressions cover UUID replay, tamper, actor/grant revocation, conflict, independent review and patrol nonmutation. Full persistent encrypted offline queue/native, checkpoint capture, concurrency/browser testing and 0039 guarded release remain pending.

- B08: scoped live internal attendance review reminders, exact pending/overdue counts for corrections and delayed reports, oldest-first pagination, 120-minute illustrative target and visible-page polling. No external delivery or automatic attendance/payroll action. Regression covers isolation, overdue count and read-only behavior. Configurable SLA, durable notification delivery and full CI remain outstanding.

- B06 release safety: pinned additive migration 0039 in guarded helper, action-specific capture windows, inactive-user fail-closed and distinct frontend scope keys. No live migration. Full persistent encrypted queue and authenticated checkpoint proof remain separate requirements.

- B06 continuation: explicit opt-in AES-GCM/PBKDF2 encrypted browser queue across reload/restart, authenticated opaque account and operating-view binding, 24h absolute expiry, per-ticket expiry, bounded storage, Web Locks compare-before-write against cross-tab overwrite, manual sync/retry and lock/discard. Unsupported browsers remain memory-only; unlock requires online identity verification; checkpoint capture/native background sync still excluded. Full functional/browser tests pending.

- C01/C02 first slice: explicit future-shift staffing target linked to active matching contract and full shift dates, revision guard and audit; scoped staffing planner shows vacancies based on eligible active deployed guards and flags overlapping shifts, employment/role, branch and deployment conflicts. Site default headcount remains planning-only; no automatic reassignment or proof of physical presence. 0040 additive; tests and migration guard pending; per-post sublocations and conflict prevention on roster writes remain outstanding.

- C01/C02 tests: synthetic contract target, stale revision, supervisor read-only, sibling isolation, overlap and leave warnings, expired contract invalidation and no attendance mutation. 0040 pinned in additive migration guard. Offline preparation rechecks encrypted queue account before issuing tickets; expiry disclaimer clarified. Full CI, per-post planning and write-side conflict/transfer controls remain open.

- C02 write-side slice: generic assignment create locks scheduled shift and officer, checks live branch scope, active employee/site and overlap; adjacent nonoverlapping shifts permitted. Generic PATCH cannot move an assigned officer/shift or reschedule a shift bound to assignments/contract target. Separate reviewed duty transfer/reschedule process and PostgreSQL race verification remain open. Regression source added; no live deployment.

- C03: retain code-knowledge-only semantics, add durable five-failed-attempt/15-minute per-round/checkpoint limit under row lock in addition to cache throttle, active deployment revalidation at checkpoint and finish, no-store one-time code responses, serialized route scheduling/rotation, overdue scanner skips existing sources and rechecks round under lock; synthetic regressions for cache reset, revoked deployment and bounded scan progress. No production timer/release change; functional/parallel PostgreSQL testing pending.

- C04: scoped patrol exception escalation now creates incident plus queued control-room case atomically, with internal deadlines, opened event and source-reference audit; supports older linked unresolved incidents without a case. No external dispatch or assignment. Fixed PostgreSQL nullable-join lock target; exact totals/25-row pagination, scope-guarded UI refresh and case status. Synthetic regression source added; runtime/CI acceptance pending.

- C05: scoped roster evidence and concurrent response capacity per candidate, one active pending/accepted/responding case per responder on new assign/reassign under employee lock, acceptance capacity check and explicit generation/event receipt; audit snapshots, busy options disabled. Unrostered candidates remain visible as not rostered (manual coordination, no physical availability claim). Mandatory on-duty-only policy/override and PostgreSQL concurrency verification remain pending. Regression source committed.

- C07/C08: append-only authenticated branch operator log backed by AuditEvent, UUID replay and branch locking, Ghana-day operator/case chronology pagination; scoped retrospective median acknowledgment/recorded response start, missing/invalid counts and recorded target adherence, severity breakdown, max 10,000 case bound; portal and synthetic regressions. No external dispatch or physical arrival claims. Full CI and operator shift-specific permissions/append-only database protections remain outstanding.

- C06/D02 internal slice: explicit contract-linked client severity target with future Ghana effective dates, no overlapping client severity period, scoped active contract validation, append-only policy and audit; new case deadlines choose a single eligible policy and retain existing timestamps. No external dispatch channels, verified delivery or contractual certification. 0041 additive; migration guard/tests follow. Contract amendment/termination policies and approval remain open.

- C09 first slice: four synthetic decision exercises in isolated client-only UI (patrol exception, declined assignment, equipment disagreement, client privacy), instant feedback and score, no live API, incident, timer, dispatch or customer data. 0041 pinned in migration guard with contract future-date, sibling-scope, overlap and deadline snapshot regression. Full browser and workflow acceptance pending.

- D03 first slice: scoped internal overdue/upcoming receivables and contract renewal queue with exact decimal recorded payment balance, currency-aware display, stale balance/due-date check, idempotent human review and audit. No invoice issuance, schedule engine, accounting posting, bank reconciliation or customer reminder delivery. Regression source committed; CI required.

- D05/D06 first slice: HR-only credential metadata, expiry/renewal watch and independent acknowledgment, and future leave planning with overlap veto and independent review. No uploaded IDs/licence scans, medical details, statutory entitlement certification, payroll or automatic roster change. 0042 additive. Recruitment/onboarding/exit, employee self-service, legally reviewed discipline and authoritative leave ledger remain open. Tests/guard follow.

- D05/D06 regression and release guard: 0042 exact pinned schema, credential review/expiry/sibling scope, leave overlap/review, new assignment veto on acknowledged leave under existing officer lock, and transfer clearance for unresolved future leave. No authoritative statutory leave, medical records, pay or recruitment approval. Full PostgreSQL concurrency/browser checks pending.

- E05/E06: GitHub backend and isolated Chromium suites now target disposable PostgreSQL 16 service (loopback 55432, fixed synthetic-only database identity, explicit guard before seeding); retain SQLite guard for isolated compatibility. CI concurrency cancellation and main/PR-only trigger reduce duplicate paid runs. Add real threaded transaction overlap race and 1,000-duty exact count/bounded-query regression. These tests have not run; CI budget still prevents jobs starting. Broader concurrency/load, browser correctness and release evidence outstanding.

- Actual isolated B06 vault unit verification: exact Git blob 6b5398171672e3517803be761517bbef4efdebab copied into disposable ChatGPT execution container, Node 22.16 real Web Crypto and simulated browser storage/locks. Six tests passed: encrypted roundtrip/IV rotation, wrong passphrase/account, tamper, cross-tab compare-and-set/discard, expiry and unsupported/weak credential. Same regression source wired into frontend CI; does not substitute for real browser/Next.js typecheck or integration tests. No VPS build/test execution or production data.

- E07/E11 integration candidate: reusable full PostgreSQL/ops/frontend/crypto and Chromium checks gate tagged runtime packaging and publication; tag ancestry must belong to main, release build uses the same exact Python runtime lock, removes duplicate main-push runtime packaging, and adds fail-closed Python and high-severity production JS dependency audits with retained reports. Source assertions committed; no claim of successful dependency scan, package, rollback rehearsal, PR acceptance or deployment. Broader security review/CSP, recovery and independent backup remain outstanding.
- Consolidation decision: preserve existing stacked PRs, reconcile the sole main-only browser pagination commit (pagination coverage retained and disposable database guard upgraded), then create one draft integration PR against main. Do not merge or tag while required checks cannot start; sequential migration 0033–0042 and rollback compatibility need real staged rehearsal. Main/production are unchanged.

- E03/F04: shared Ghana-time input and exact two-decimal money display; generic edit forms convert timestamps, correct selected record branch, preserve API currency; attendance/patrol/evidence forms clarify Ghana time. Existing fixed-GHS finance modules and remaining timestamp views follow. Node regression source committed; CI required. Reconcile E07/E11 partial markers with prior release-gate commits.

- A11/A13 race and recovery hardening: explicit pre-POST encrypted retry-ID write supersedes queued/in-flight autosaves, blocks new autosaves until complete and rejects invalidated explicit writes instead of silently continuing. Strict recovered draft and envelope validation, synchronous unlock guard, submission lock released through finally even if confirmation errors; clear list on refresh error. A13 refresh persisted deadline before comparison. Pure write-gate and recovered-data regressions added. Full browser acceptance pending. E03/F04 exact helper and tests hash verified; three tests passed in each of America/Los_Angeles and Asia/Tokyo plus strict helper typecheck. Ghana display and shared cedi formatter propagated to operational and financial components; full portal typecheck/visual review pending.

- E01/E02/F02: protect main workspace record/branding/branch/inspection/editor reads with scope and monotonic request identity; hide stale data, remount workflow subtrees on company/branch/section change, reset forms and close old-scope dialogs. Navigation current-page semantics, labelled groups, skip link, mobile drawer focus containment/Escape and background inertness; theme scrollbars, responsive controls and four KPI columns. Requires browser and full portal typecheck; no certification of complete tenant isolation or visual acceptance. A11 draft gate and shape tests 3/3 passed in isolated Node and strict helper typecheck, exact Git blob hashes matched.

- E01/E02 regression: mobile browser test now checks hidden closed drawer, focus on close, reverse/forward focus wrap, Escape and focus restoration before navigating. Gate older refresh/save callbacks before initiating a new request; guard branding save callbacks. Browser tests are committed but unexecuted.

- E04/A09: bounded durable handover-reminder scanner (0043 ScanCheckpoint) serializes workers, freezes cycle ceiling/cutoff, commits reminders and cursor in one transaction, resumes after interruption and handles SIGINT/SIGTERM between batches; timer source uses limits and logs counts only. Original full scan retained for compatibility tests. Invalid patrol scan arguments now fail nonzero. Regression source for resume, cycle completion and replay; pinned migration guard follows. No timer activation. Broader job framework, cancellation of other scanners and live recovery evidence remain open.

- E04 migration guard: 0043 ScanCheckpoint pinned to exact Git blob 828d0c4491c9d3654193f8e6ac953166e652ebe9 and only CreateModel allowed. Existing live migration helpers remain inactive; full CI and staged rollback required.

- D04 first slice: linked customer credit proposal with exact invoice/payment snapshot, subtotal/tax/unpaid capacity, independent HQ finance review, idempotent submission and concurrent invoice lock. No credit document issuance, accounting reversal, bank reconciliation, refund or balance mutation. Those require verified original AR journal link, posting period, tax/account mapping and independent approval. Additive 0044; UI/tests/guard follow.

- D04 credit proposal portal and exact-decimal unit regressions added; migration 0044 pinned to 9e95779d4821c2a32465ca9dc3c689457868b64a. All monetary records remain unchanged; full Django/API/browser acceptance and actual accounting link/posting design remain required.

- D04: exact source/test Git blob hashes verified, isolated decimal unit tests 3/3 passed. Added API scope, replay, independent HQ review, reservation limit, stale payment and no-posting regressions; Django execution still blocked. E11: reject malformed/oversize login requests without server error and prevent demo login with malformed foreign-branch or inactive-branch grant; regression source pending CI. F06/E12: committed customer onboarding/role guide and go-live acceptance matrix. Guides are draft operational controls, not customer approval or complete tenant activation.

- F01: tenant appearance reads no longer create rows; live valid grant and no-store scope, serialized parent-row update, optimistic revision checked by current studio (legacy PATCH clients may omit), explicit publication confirmation, saved/preview shared validated contrast tokens, accessible template/palette selection. Four existing templates retained. Added source regressions for stale edits, denied reads/no-write and theme contrast; native presentation and full visual/API acceptance remain open.

- F01 isolated theme tests: exact Git blob hashes matched; 2/2 Node tests and strict TypeScript helper check passed, including 4,096 combinations of RGB values. Full Django/browser suite remains pending.
- B07 first slice: scoped manual attendance-to-payroll reconciliation proposal register, exact approved correction + ended same-month duty + matching draft payslip snapshot, decimal direction/amount, separate HR requester, independent HR reviewer and independent HQ finance reviewer, idempotent submission and stale-source veto. No payroll value, ledger, statutory, payout or employee entitlement changes. Additive 0045; UI/negative tests and guard follow. Actual posting remains gated on advisor-approved labour/payroll policy.

- B07 portal review register and candidate paging, separate stage review, retry ID, negative Django regressions (scope, stale draft, independent reviewer, no posting), and pinned migration 0045 7fab49bdd2bebecbe0e87a75c7dd21405e8c7c31. One non-rejected proposal per assignment enforced under assignment lock, prior HR authorization rechecked before review. Actual Ghana payroll posting and statutory approval remain blocked. Functional integration tests not yet run.

- B07 fixture review corrected calendar-boundary test data to remain inside the existing 14-day correction window. Restricted review API exposes the frozen source attendance and draft net pay for independent assessment; never a payroll posting instruction.

- E07 integrated release preparation: pinned baseline and all 13 migrations 0033–0045 in pure ordered-forward-suffix verifier, negative regression tests, disposable PostgreSQL CI-only upgrade command from empty baseline 0032 with synthetic legacy handover and old-model insert/update checks after migration. Existing single-leaf live migration helper cannot execute an integrated tag; do not bypass it. CI workflow now requires rehearsal; actual production operator helper and independent restore/rollback certification remain outstanding. No migration or release was run.

- F03/F05 first slice: platform-only independently reviewed company trial/subscription terms, exact prior-plan revision, UUID replay, free trial validation, manually entered GHS subscription terms, advisory usage counters for active branches/staff/accounts, expiry status, no automatic charge or access restriction and no commercial terms for the demo tenant. HQ administrators see approved terms only. Additive 0046; portal, initial administrator activation, tests and migration pins follow. Public self-service verified signup, enforced entitlements and payment provider approval remain outstanding.

- F03/F05 portal and controlled initial admin activation source: platform plan proposal/independent decision, tenant HQ approved-only history, capacity indicators and expiry, exact prior revision, manual GHS terms. Dry-run-first command requires existing verified non-employee account without grants, unassigned non-demo tenant, current approved plan, distinct active platform authorizers and opaque externally approved change reference; no account/password/email creation. No commercial activation executed. Tests and 0046 pins follow. External approval evidence is operator-verified, not cryptographically attested by the CLI.

- F03/F05 regressions for exact free/paid term validation, advisory usage, independent platform decisions, company approved-only read, demo exclusion, stale/revoked approver, initial admin dry-run/replay, and expiry without access revocation. 0046 pinned in both additive guard and integrated upgrade chain: c668998518e492b0f166d61e062fb33e5a9c8534. Integrated rehearsal now uses a distinct older-schema assignment pair for post-upgrade INSERT. No live activation or payment. Pure tests and candidate static verification follow.

- Final review hardening: initial tenant activation now rejects existing operational model records and non-configuration audit history, even if the tenant has no grants. B07 cumulative increase/decrease limits use all non-rejected proposals under the draft payslip lock; unposted increases cannot offset proposed deductions. Added exact-decimal tests and Django scope/cumulative regressions. All eight prior batch commits (through 3457845) statically checked: 94 Python, 2 shell, 3 YAML, 15 pinned migration blobs incl. baseline; 7 verified deployed / 41 partial / 7 unimplemented / 2 approval-blocked. Theme 2/2, plan 2/2, terms 3/3 pure tests passed against exact source hashes. Actual CI still blocked; no deployment.

- Batch checkpoint (2026-11-28): exact GitHub source/test blob hashes verified in disposable ChatGPT container; F01 contrast/token tests 2/2 and strict helper typecheck; integrated migration plan 2/2 against final 14-step chain; F03/F05 term tests 3/3; B07 exact cumulative amount tests 3/3. No full Django/React/PostgreSQL/browser execution because GitHub Actions jobs still cannot start. Eight obsolete runtime release directories (~1.31 GiB total) remain beside protected current and rollback; VPS 71% and 93G free. Git checkout status attempt refused dubious ownership, so cleanliness is NOT established; no source/reset/deletion or permission bypass. Next dependency: restore authorized CI capacity, execute entire PR and fix actual failures, verify independent recovery, design/verify integrated production migration executor, stage checksum runtime and prove rollback. Remaining unimplemented: A14, B04/B05, D01/D07/D08, E08. E09/E10 await independent recovery approvals. F03/F05 partial only: public verified signup, real entitlement enforcement and payments still absent. B07 partial only: no statutory or payroll posting. No untested production changes.

- B05 first slice: optional, default-disabled independent post confirmation with Ed25519 public-key pairing, separate HQ approval, revocation, live named site-deployed supervisor authentication, visit/device/site/officer-bound canonical two-minute challenge, five-issue/five-signature-attempt limits and atomic single-use consumption. Existing checkpoint code workflow remains unchanged; no GPS, location, camera or private key intake, public demo accounts excluded. Additive 0047; UI, synthetic API tests and pins follow. Actual QR/NFC transport, hardware provisioning, physical acceptance and approved operational policy remain open. No activation.

- B05 manager pairing/approval/revoke and officer/verifier manual challenge exchange portal, private no-store scope, canonical signature unit tests and synthetic API tests (default disabled, wrong account, replay, expiry/revocation, no physical proof). Migration 0047 pinned b4ee9d08248c48b81ef0e5e6649771603fb07e87 in both guards. No camera/NFC reader or external key-storage integration; manual transfer is the initial carrier only. Actual pairing and production feature flag remain disabled pending approved site/privacy and hardware custody procedures.

- A14/D01 first slice: default-disabled, independently reviewed minimal client status release per ended approved handover or resolved/closed incident and current signed contract. Opaque verified consent/retention reference, exclusive 1–30-day expiry, exact site/client-only named-account grants, live authorization, source revision revalidation and revocation. Client response allowlist only site, day, category and internal status; no source ID, officers, narrative, attachments, raw evidence or physical proof. Additive 0048; UI/tests/pins follow. Actual consent, client account provisioning, evidence custody and operational activation remain unapproved.

- A14/D01 review portal and dedicated client-only workspace navigation, default-off status, no raw evidence or internal source data in client response, tests for exact allowlist, sibling/general client denial, separate review, stale source/contract/grant revocation. 0048 pinned 6d721b57c33ec27c22674631e1c63e56a7804f00. B05 pure cryptographic unit tests 2/2 passed in isolated container against exact Git blobs 898ac70a and 37093262; Django and browser tests remain unexecuted. Real sharing remains disabled and requires independent policy/recovery approvals.

- B04 first slice: default-off independently reviewed per-site location policy, approved center/radius/accuracy/validity and external consent/retention reference; current guard assignment window, live site and grant scope, no-store short-lived policy retrieval. There is intentionally no location submission or assessment endpoint, no officer position retention and no attendance mutation. Additive 0049, local-only browser calculation and UI/tests/pins follow. Independent policy/legal and device acceptance remain open.

- B04 manager policy workspace and one-time officer local preview with explicit consent, fresh authorized policy recheck, 15-second permission timeout, browser accuracy envelope, uncertain classification for stale/poor/boundary data, one-minute result display and no coordinate/result state beyond transient calculation. No POST endpoint, no tracking or attendance impact. Added synthetic API and pure math tests. 0049 pinned 190900a2e3db7eb108b68f095dd64aa933261cd0. Production flag remains off; actual device permission/browser acceptance and independent policy approval still required.

- B04 pure local geofence tests 3/3 and strict helper TypeScript check passed in isolated container (Git blobs 33424b7 and 2243263). D07/D08 first slice: internal HQ finance readiness reviews for recorded approved payroll (bank/MoMo/mixed proposal) or statutory review (approved/paid source), exact cent-balanced aggregate and source-row hash, idempotent submission, independent review and stale source veto, unresolved/unposted adjustments block readiness, external provider/advisor reference and policy version. No recipient details, payout adapter call, payroll status change, automatic tax calculations or statutory filing. Additive 0050; UI/tests/pins follow. Actual provider approval, destination validation, payment execution/reconciliation and advisor-approved Ghana statutory implementation remain outstanding.

- D07/D08 HQ finance portal, source totals and fingerprint review, internal draft summary validation, replay/withdrawal, distinct reviewer and stale source tests, no individual payment destination, statutory values or external actions. 0050 pinned e562d958e5e61fc3aada2c3ebe8b8cb421e941c3. Pure aggregation tests pending isolated execution; full Django and browser verification blocked. Real provider rails, settlement/reconciliation and Ghana statutory advisor/rule approval remain outstanding.

- E08 read-only audit (2026-11-28): eight older Python-capable runtime archives have matching non-draft/non-prerelease GitHub tag/source identity, SHA256SUMS receipt and GitHub asset digest; no archive restoration or removal performed. All are below the 30-day age threshold and not eligible for frontend-only early pruning. Live current and rollback protected. VPS 72% used, 87G free. Scoped read-only Git status found 11 dirty entries: one exact candidate blob match, ten different/absent from candidate. Preserve checkout and all releases; reconcile source provenance and demonstrate recoverability before any deletion. No changes to unrelated projects.
- A14/D01 compile fix splits duplicate contract date query keywords into separate filters; added synthetic ended-handover approval/withdrawal allowlist test. B04 review displays configured site centre to authorized staff before decision. Full integration acceptance still pending.

- Whole-candidate Python bytecode compilation caught three repeated keyword syntax failures, including one remaining duplicate contract end date and the location radius constraint in the model and unreleased migration 0049. Corrected both query sites and expressed the radius maximum with separate Q expressions; 0049 has never been deployed and its corrected blob is pinned in both release guards (056e064fdcbb84791bbe71f4cf4c6e7c80f806c8). Re-run whole candidate compilation. D07/D08 isolated exact-source payroll summary tests 2/2 passed (blobs 2f8f2821 and cfbaa1d5); no Django/financial integration execution.

- E07/E11: hardened runtime download and staged tree verification. Strict single-archive receipt, GitHub advertised asset digest, manifest/full dependency requirement, bounded archive expansion, explicit directory parents, no symlink descendants/dangling/cyclic links, full content/mode/link comparison for fresh or existing trees and atomic incoming placement. Existing modified trees fail closed; no in-place repairs. New operator verifier must be installed alongside deploy script. Tests and isolated verification follow; production deployment unchanged.

- E07/E11: four isolated archive tests passed against exact source/test blob hashes 220a16a1 and e42fb97a (synthetic archives, no VPS writes). Added `plan-chain` staged production preflight (no schema apply), explicit PostgreSQL repeatable-read READ ONLY transaction and rollback, pinned migration files, complete applied history and exact forward suffix, safety flag and canonical vault checks. Release workflow now runs archive validator on packed and extracted runtime. Synthetic tests reject unreviewed applied migrations; full PostgreSQL and tag build acceptance pending. Production multi-migration executor and independent recovery approval remain open.

- C05/E06: identified initial responder assignment and acceptance without the shared employee row lock. Case-to-employee lock order now covers assign/reassign, accept/decline and response start; capacity rechecked under lock. New intake/assignment rejects inactive branch/site, malformed incident candidates and backup lookup are structurally scoped, historical cases retained. Added sequential capacity, malformed-import scope and threaded PostgreSQL two-manager contention regressions. These Django tests remain unexecuted until authorized CI capacity. Archive extraction additionally rejects privileged modes and does not preserve archive permissions as root.

- B01/B02/C01/C02: generic roster create now accepts scheduling data only; existing attendance/timestamps cannot be overwritten via roster PATCH/PUT; shift/assignment removal only for unreferenced, unrecorded future schedules outside the 60-minute check-in window. Row locks prevent concurrent attendance edits or cascade deletion. Malformed imported assignments excluded from generic reads; planner reports non-identifying malformed counts, matches deployment contract once a valid target is chosen, and treats exact midnight end as exclusive. Added synthetic scope, history, midnight/contract and privileged archive-mode regressions. Direct manager attendance recording requires reviewed workflow rather than generic roster edits; manual supervisor correction policy remains open. Django/portal regression execution remains blocked.

- A08–A13/B01/B02/E06 follow-up: handover register, audit history, retry lineage, CSV export and decision endpoints now use shared structural tenant/site/shift scope (malformed imports hidden; genuine same-company historical manager access retained). Review acquires assignment rows in PK order before locking the handover; self-service/correction attendance locks only the source row rather than all joined employee/site/shift rows. Review validation conflicts return a controlled 409. Exact shift end is exclusive for new check-in. Added malformed import, export, decision and end-boundary regression cases. Full PostgreSQL/Django/browser execution remains required.

- B01/B02/E01/E02 follow-up: own-duty roster GET accepts validated optional organisation/branch filters intersected with live guard scope before pagination; portal and attendance correction/offline target selectors now use identical selected scope. Exclusive check-in end matches backend. Attendance correction actions use synchronous in-flight lock, captured payload, mounted and request-generation checks before posting after confirmation; stale load/scope cannot submit a previous dialog. Added API filter/invalid ID regressions; full frontend/browser/DB verification still pending.
- Exact-source isolated verification (2026-11-28): runtime upgrade pure tests 2/2 passed (19 valid prefix positions, nine negative plan/history cases; Git blobs 2d596a8f and d8fc86a4); archive guard 5/5 passed (Git blobs f3ab0ad4 and f474e7c3), including privileged file mode rejection. Python 3.13 isolated environment, no project dependencies/production DB/VPS build. Does not certify PostgreSQL execution or actual Next.js package compatibility.

- E07 release activation follow-up: replaced fragile post-switch shell/unit-file edits with a narrow coordinated activation helper for already-canonical API/web services. Existing current and rollback targets validated; baseline health required; both pointers compensated on restart, health, caught interruption or rollback-pointer update error; rollback health must be independently checked before reporting verified. Production privacy flags checked before candidate activation. Seven isolated temporary-directory fault-injection tests passed (exact expected Git blob hashes 789f9355eb1750f6e03bbe0584d18670cdc0bcbc and 811fbbbd8b28f286a1edc0b3721090a9118333c0). No real service operation or deployment. Power loss/SIGKILL and independent recovery remain open.

- E07 activation exact-source verification detected a stray quote in the first committed synthetic test fixture; corrected it before proceeding. Recovery now independently attempts both pointer restorations, restarts the former current whenever its pointer is confirmed even if secondary rollback metadata fails, and explicitly refuses missing/mismatched/busy inherited project/shared deployment locks. Nine isolated tests passed against expected Git blobs 13fd388a3295cdb2f3564731581a51d6d9d15c65 and 08c72b696fea04ae51633519a944f97e5acf945f. No real service restarts, schema changes or release activation.

- 2026-11-28: E07 activation preflight now pins the observed canonical systemd API and web ExecStart entrypoints as well as WorkingDirectory; an old release path, shell wrapper, ignored failure or multi-entrypoint configuration fails closed. Synthetic unit test added. This deliberately requires review before changing service arguments. Live v0.4.2 current/rollback and HTTP 200/200/403 confirmed; disk 74% (83G free). GitHub Actions run 46189166499 still refused job startup due to budget; no service restart, migration or release activation performed.
