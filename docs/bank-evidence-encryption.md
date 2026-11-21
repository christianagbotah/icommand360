# iCommand360 — AES-256-GCM bank statement evidence protection

**Status:** private staging. Encryption protects stored bank statement file bytes and detects local tampering; it **does not authenticate the statement as issued by any bank**, authorize a real transfer, encrypt database metadata, or replace independent bank confirmation.

## Storage

Original bank CSV bytes are **encrypted with AES-256-GCM before any database write**, using a fresh 96-bit nonce for each file. The authenticated encryption *associated data* binds the ciphertext to organisation, branch, bank asset ledger account and the SHA-256 of the original file. In PostgreSQL the historic `BankStatementImport.raw_csv` column contains an `ICB1:<key-id>:<nonce+ciphertext+tag>` binary envelope; despite its legacy name it **must never contain plaintext**. Raw CSV content remains unavailable through normal web/API/admin interfaces.

- SHA-256 of the original plaintext file is stored separately for duplicate prevention and evidence provenance. It is **not a secrecy mechanism**.
- Encryption and decryption keys **never enter the Git repository, database or client bundle**. One separate runtime secret `IC_BANK_EVIDENCE_KEYS` defines the active and old key IDs. For example: `k2026=<redacted>` is **not** a valid value; use `k2026:<base64url-encoded-32-random-byte-key>`. Never paste actual values into logs or issues.
- The **first** configured key is active for new encryption. Remaining keys permit decryption of older records while a rotation runs. Every value must be exactly 32 random bytes, encoded as Base64 or Base64URL. Key IDs must be unique, 1–16 ASCII letters, digits, underscore or hyphen.
- There is no production fallback: **missing, wrong, weak or unavailable keys block evidence imports and postings.** Only `DJANGO_TESTING=1` creates a deterministic isolated test key.
- The API decrypts in server memory only when independent finance review requires it, verifies the authenticated tag and original SHA-256, then validates that **all bank transaction rows**, dates, directions, amounts, descriptions and branch/account ownership still match the encrypted source file. It fails closed on corruption.

## Operations

1. Securely generate a new independent 32-byte random encryption key in a protected runtime secret store. Set `IC_BANK_EVIDENCE_KEYS` on the API service, without echoing the key or placing it in version control; use file permissions `0600` and privileged OS process access controls. Keep separate encrypted off-server key escrow so encrypted backups remain recoverable. Back up the database **before** moving legacy evidence.
2. Run `python manage.py secure_bank_evidence` to inspect encrypted/current-key, older-key and **legacy plaintext** counts. This is a dry run and never prints source bytes or keys.
3. If all old keys are available and the database is backed up, run `python manage.py secure_bank_evidence --apply`. The command updates each record inside its own transaction, validating original plaintext checksums or authenticated old-key tags. It is resumable and preserves bank-import IDs and SHA-256 hashes. No external users receive decrypted file bytes.
4. Run `python manage.py secure_bank_evidence --fail-if-legacy` to confirm there is **no unencrypted evidence**. Reconcile a test bank statement in staging and check CI before production rollout.
5. For rotation, **prepend** the new key ID and key in `IC_BANK_EVIDENCE_KEYS` while keeping previous keys (e.g. `new:key,old:key`), restart API, back up database, execute the command with `--apply`, verify records, and only then consider retiring old keys. Retain old key escrow for old encrypted backups. Never delete the only decryption key.

## Security boundaries and outstanding production work

- **Encrypted at the application/database-content level**. Disk images or backups from before encryption may still contain plaintext: protect or retire legacy backups separately. Runtime access to a privileged API process can expose plaintext in memory.
- **Bank authenticity is still unverified.** A malicious user with finance import rights may upload a fabricated statement, even if encrypted at rest. Independent approval, bank-account ownership checks and authenticated bank-origin channels remain prerequisites for production treasury processing.
- Bank transaction metadata, statement references, account display names and some ledger narrative fields remain visible to authorized finance roles; this milestone does not encrypt every financial field.
- Retention, external KMS/HSM custody, key escrow recovery drills, bank certification, transaction completeness checks and authenticated bank API/statement signature validation remain open.
