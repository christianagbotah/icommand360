# iCommand360: real browser acceptance in isolated GitHub Actions

The **iCommand360 isolated browser acceptance** workflow runs Chromium
against a fresh Next.js and Django stack on a disposable GitHub-hosted
runner. It is not a read/write test against Cedar customers or any VPS
database.

## Security and isolation

- No GitHub deployment keys, shared VPS tokens, real account credentials
  or connected production databases are provided to the browser job.
- CI=true, DJANGO_TESTING=1, a loopback-only origin, and a disposable SQLite
  database under GitHub's RUNNER_TEMP are all mandatory.
- The fixture creator checks the database backend and resolved database
  location before inserting synthetic companies, branches, users or shifts.
- The test generates short-lived random synthetic user passwords, writes
  the fixture with permission 0600 and never prints credentials.
- The portal and Django API are started on loopback ports 3158 and 8184.
  Browser navigation outside the exact loopback origin is refused.
- Screenshots are preserved only as restricted private-repository CI
  artifacts when tests fail, with synthetic data and seven-day retention.

## Browser acceptance coverage

1. Sign in as an assigned officer through the real login and session cookie
   flow, then open the personal duty roster.
2. Request a manual attendance correction with check-in time and reason,
   use the actual confirmation dialog, and see the request pending.
3. Log in as a manager in another branch; verify that their request queue
   cannot reveal the original guard's request.
4. Log in as the correct branch supervisor; review before/after values,
   give a written explanation, and approve using the real confirmation dialog.
5. Refresh the officer's session and confirm the approval is visible,
   without sibling-branch disclosure.
6. Open the supervisor queue at a narrow 390 px touchscreen viewport,
   exercising the mobile drawer and checking for horizontal overflow.

The workflow uses the same Next.js production build and Django application
code as the release. This is not a browser-only static screenshot test.

## Running

Push a relevant change to main, open a pull request, or manually start the
**iCommand360 isolated browser acceptance** GitHub Actions workflow.
Never use its fixture outside the GitHub test runner. This workflow does
not run the production deploy script or alter release symlinks.

Browser acceptance remains separate from PostgreSQL query behavior, backend
unit tests, security review, local encrypted evidence backup and
independent offsite disaster recovery.
