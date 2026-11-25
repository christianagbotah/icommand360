# iCommand360 — Evidence retention review inbox

## Access and purpose

The Head Office evidence review inbox is part of Security control room. An active
company-level admin/executive can review the custody schedule across all
company branches or a selected branch. A platform superuser is also allowed.
Branch-only accounts, guards, revoked users and other tenants are denied
server-side.

This is a read-only manual-review inbox. A due date or expired review is
never an automatic destruction, release, export or transfer instruction.

## Filters

- Due and overdue: any retention review scheduled through today's Ghana date.
- Next 30 days: reviews after today and within 30 calendar days.
- Legal holds: any active hold, including records with no review date.
- All scheduled: records with dates or active legal holds.

All views show counts for due, upcoming, active holds, and holds with no date.
Each page contains no more than 50 records. Pages and branch filters require
a valid authorized organization ID.

## API and sensitive-data policy

GET /api/v1/control-room/evidence/retention-reviews/?organisation=1&view=due&page=1

The optional branch parameter scopes this queue to one branch of that company.
The response contains case ID, evidence ID, incident reference, title, branch,
evidence kind, review date, days remaining/overdue, legal-hold flag and
independent review state. It never includes file bytes, storage keys, original
filenames, SHA checksums, evidence text, camera/recorder references, credentials
or custody justifications. It uses Cache-Control: private, no-store, max-age=0.

No data is written on GET. No external message is sent. The portal refreshes
while visible, and updates promptly after an authorized custody action.

## How to operate

1. Open Security control room then Evidence retention reviews.
2. Select a review filter and optionally a branch.
3. Open Review case evidence to inspect the record through the existing
   authorization-checked evidence panel.
4. Only authorized Head Office personnel can place/release a hold or change a
   future review date with a reason through the existing audited action.
5. Follow approved client, legal and security processes for any change to
   record preservation. The application does not delete anything here.

## Pending release gates

Real-client evidence file intake remains controlled by the independent
offsite recovery, encryption-key escrow and legal security-release checks.
This queue neither establishes a retention policy nor guarantees proof of
notification, forensic immutability or physical CCTV availability. No automatic
SMS, email, app push or disposal is implemented.

## Manual review completion (November 25, 2026)

An authorized, active company-level Head Office admin/executive can record a
completed **manual custody review** from a scheduled review or active legal
hold. The new action is `record_retention_review` on the existing audited
`POST /api/v1/control-room/evidence/{id}/custody/` endpoint. This action is
separate from the original incident evidence's independent content-verification
status. The person recording the manual retention review must not be the
original evidence submitter.

The request must contain a justification of 10–1000 characters (`note`) and
`review_on` as a future calendar date, within 10 years. The original scheduled
review date is recorded in the audit history; the new review date replaces it.
The evidence record stores the last manual custodian, time and explanatory
note. Multiple manual completions on the same calendar day are rejected.

This transaction **does not release an active legal hold, change the original
content-verification decision, delete any bytes, alter a checksum, attest that
CCTV video was fetched or authorize disposal**. It creates a separate audit
event in the same database transaction as the schedule update; if the audit
write fails, the entire review update rolls back. The summary queue shows only
the previous review timestamp, never the private note. Authorized case details
may display the Head Office note.

A manual review is an operational record of inspection and rescheduling, **not**
a legal retention certification or evidence disposal approval. Independent
contractual retention/disposal authorizations, encrypted off-VPS recovery and
other existing production release gates remain unchanged.

### Deployment-order backup safeguard

The evidence inventory deliberately defers the three new nullable manual-review
columns so encrypted pre-migration snapshots can be created and verified while
the old production schema is still active. This preserves the fail-closed
file-integrity checks (original bytes, checksum, private path and custody
ownership) without requiring schema migration before a safety snapshot.
