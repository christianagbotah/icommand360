# D04 — Invoice issuance origin integrity

Candidate based on reviewed main aa437d6. Reuse the same unique reviewed-invoice origin check for historical overlap exemptions and issuance. Require contract/client/company/branch consistency, unique independent proposal and decision, exact draft values and dates, canonical v4 identifier, earlier completed billing month, and explicit independent coverage confirmations. Revalidate when posting, not only proposing. A conflict fails closed without journals or issuance.

Three PostgreSQL regressions cover same-actor review, conflicting decision history and provenance changed between proposal and posting. No production flag changes, new schema, or external billing/delivery. No statutory tax invoice certification.

Execution backlog D04 remains in progress; merge and deployment require independent verification. This branch does not change the staged v0.5.0 release.
