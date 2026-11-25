# iCommand360 platform resilience monitoring

## Scope and access

The system implements a **read-only platform administrator** monitoring panel
under **Platform resilience** in the iCommand360 portal. This is not a tenant
Head Office or client-specific report: infrastructure health for the shared
multi-tenant VPS is limited to authenticated, active Django **superusers**.
Corporate executives, branch managers, guards and unauthenticated users
cannot query the endpoint.

API: `GET /api/v1/system/resilience/`. Server-side authorization is
mandatory; simply hiding the menu would NOT protect this endpoint.

The platform console also includes a bounded **Action required** queue of
fixed, non-sensitive remediation notices: unhealthy local backups, unavailable
ClamAV/virus definitions, capacity warnings and unverified independent offsite
recovery. This queue is computed automatically from each health snapshot;
it cannot acknowledge, dismiss or conceal an active infrastructure problem.
It is **in-app status only**, not an SMS/email/push alert and not evidence that
an operator was notified outside the portal.

The response contains a sanitised allowlist of operational status keys:
local encrypted backup freshness, malware scanner / signature freshness,
offsite disaster-recovery state and VPS disk capacity. It **never** exposes
encryption passwords, credentials, snapshot IDs, private backup repository
URLs, incident metadata or original evidence content.

## Protected producer and data freshness

- Root-installed collector:
  `/usr/local/libexec/icommand360/resilience-monitor.py`
- Dedicated systemd job: `icommand360-resilience-monitor.service`
- Refresh timer: `icommand360-resilience-monitor.timer`, every ~15 minutes
- Output: `/run/icommand360-resilience/summary.json`
  - Directory owner root, group lightworld, mode 0750
  - File owner root, group lightworld, mode 0640
  - Written atomically after protected checks
- Django API verifies that owner/permissions are safe, refuses symlinks,
  rejects malformed schema, and returns HTTP **503** for absent or
  older-than-25-minute status rather than showing a misleading green result.
  Responses carry `Cache-Control: no-store`.
- The browser refreshes the read-only summary every 60 seconds while the
  platform administrator is viewing the page.

The collector reads **only** systemd unit state, the root-protected local
and offsite verification receipts, ClamAV signature metadata and operating
system disk-usage statistics. It does not decrypt or alter backups, initiate
any malware scan, connect to any backup provider or modify customer data.
Source files are deployed as trusted, root-owned copies, never executed by
systemd directly from the app-writable Git checkout.

## Health interpretation

**Encrypted local backup:** healthy only with an existing 0600 root-owned
verified restic snapshot receipt no older than 30 hours, an enabled/active
daily backup timer, and a successful last backup service run. Missing/stale
checks remain visible as a problem.

**Malware scanner:** healthy only with a running dedicated ClamAV daemon,
a successful self-test within 2.5 hours, signatures updated within 72 hours,
and both related timers active. Scanner errors remain fail-closed for
quarantined evidence.

**Independent offsite recovery:** not configured until an authorized remote
destination is actually installed. A remotely downloaded backup may be
labelled `remote_copy_checked`, but is **never** automatically labelled
independent-host certified. A root-owned offsite receipt created on the
original VPS does not prove survival of that VPS.

**Disk space:** warning from 85% used and critical from 95%. Do not assume
the system has enough capacity for additional long-retention CCTV evidence.

**Real-client evidence intake:** remains independently gated and requires
offsite preservation, key escrow and approvals; monitoring cannot enable it.

These are scoped operational signals, not guarantees of disaster recovery
compliance or immunity to malware.

## Disk capacity audit and targeted housekeeping (2026-11-25)

The shared VPS was at approximately 92% used during the audit, with other
active projects and shared system logs contributing to the total. The iCommand360
frontend build directory contained approximately **403 MB of regenerable Next.js
webpack production build cache**. After confirming no frontend build was running
and that the deployed build ID was present, only that cache was deleted.
The live iCommand360 portal and API continued returning HTTP 200. Removing the
cache does NOT delete the deployed `.next/server`, `.next/static` build,
application source or its PostgreSQL environment.

The webpack cache may regenerate whenever a future build is run. Do not delete
it while a build is active. The shared VPS root/pnpm caches, journal,
other application folders, database, incident evidence, legal holds and all
encrypted backups were deliberately left unchanged.

A storage warning cannot be declared resolved by deleting a few files if the
host remains above the monitored **85% warning threshold**. The current
remediation must be coordinated for the wider shared VPS with active projects,
before substantial real-client evidence intake is approved.

## Administrator read-only verification

```bash
systemctl is-active icommand360-resilience-monitor.timer
systemctl show icommand360-resilience-monitor.service -p Result -p ExecMainStatus
journalctl -u icommand360-resilience-monitor.service --no-pager -n 20
stat -c '%a %U:%G %n' /run/icommand360-resilience \
  /run/icommand360-resilience/summary.json
```

**Do not** change the permissions to 0777, expose the summary on a static
website or broaden the endpoint to tenant Head Office roles.

The monitor's status is purposely shown as **Attention** when an
independent offsite repository is not configured, even if the local backup
and the antivirus scanner are healthy. The actual backup's separate timer
is never disabled or restarted by the monitoring function.

## Pending controls

1. An approved offsite storage provider and documented encryption-key
   escrow, with an independent-host restore test.
2. A reliable external route for out-of-band failure notifications.
   Systemd journals and this on-demand portal are monitoring, not proof
   that anyone was notified. Do not configure email/SMS credentials or
   send messages without provider and recipient authorization.
3. Disk-capacity remediation on the shared VPS. Remove only verified
   redundant files; preserve legal holds, encryption keys, database
   archives and the one-project-one-app-directory policy.
4. Real-client evidence readiness approval by security/legal authorities.
