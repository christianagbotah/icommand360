#!/usr/bin/env python3
"""Write a pg_dump custom archive without putting database credentials in argv."""
import os
import subprocess
import sys
from urllib.parse import unquote, urlsplit, parse_qs

source = os.environ.get("DATABASE_URL", "")
if not source:
    sys.exit("DATABASE_URL required")
parsed = urlsplit(source)
if parsed.scheme not in ("postgres", "postgresql") or not parsed.path.strip("/"):
    sys.exit("A PostgreSQL database URL is required")
env = os.environ.copy()
env.pop("DATABASE_URL", None)
env["PGDATABASE"] = unquote(parsed.path.lstrip("/"))
if parsed.hostname:
    env["PGHOST"] = parsed.hostname
if parsed.port:
    env["PGPORT"] = str(parsed.port)
if parsed.username:
    env["PGUSER"] = unquote(parsed.username)
if parsed.password:
    env["PGPASSWORD"] = unquote(parsed.password)
params = parse_qs(parsed.query)
for key, env_name in {
    "sslmode": "PGSSLMODE",
    "sslrootcert": "PGSSLROOTCERT",
    "sslcert": "PGSSLCERT",
    "sslkey": "PGSSLKEY",
}.items():
    if params.get(key):
        env[env_name] = params[key][0]
subprocess.run(
    ["/usr/bin/pg_dump", "--format=custom", "--no-owner", "--no-acl"],
    env=env, stdout=sys.stdout.buffer, check=True, timeout=300,
)
