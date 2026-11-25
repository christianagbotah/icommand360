#!/usr/bin/env python3
"""Assemble a minimum, source-SHA-labelled iCommand360 Linux runtime.

Run in GitHub Actions only, after pinned pnpm install, Next standalone build
and Django collectstatic. Never package operator credentials, customer data,
evidence, PostgreSQL files, dev dependencies or test suites.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

BLACKLIST = {
    ".env", ".git", "private-evidence", "node_modules-dev", "tests", "__pycache__",
    ".pytest_cache", "test-results", "coverage", ".next-predeploy", "local.sqlite3",
}
ALLOWED_BACKEND = ("config", "operations", "manage.py", "requirements.txt",
                   "runtime-requirements.lock", "staticfiles")


def safe_copy(source: Path, target: Path):
    if source.is_symlink():
        raise ValueError("Build source unexpectedly includes symlink")
    if source.is_dir():
        def skip(directory, names):
            return {name for name in names
                    if name in BLACKLIST or name.endswith((".pyc", ".pyo", ".sqlite3"))
                    or name.endswith((".pem", ".key", ".p12", ".pfx"))}
        # Preserve pnpm's relative runtime links. Dereferencing the Next link
        # breaks Node resolution of next -> .pnpm/next/.../styled-jsx.
        shutil.copytree(source, target, ignore=skip, symlinks=True)
    elif source.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    else:
        raise FileNotFoundError(str(source))


def check_tree(staging: Path):
    count = 0
    for path in staging.rglob("*"):
        relative = path.relative_to(staging)
        if path.is_symlink():
            target = path.resolve(strict=True)
            if Path(os.readlink(path)).is_absolute() or not target.is_relative_to(staging.resolve()):
                raise ValueError("Runtime symlink escapes the package")
        elif not (path.is_file() or path.is_dir()):
            raise ValueError("Unsafe runtime file type")
        if any(part in BLACKLIST or part.startswith(".env.") for part in relative.parts):
            raise ValueError("Excluded private or development path in runtime")
        if path.is_file():
            if path.suffix in (".pem", ".key", ".p12", ".pfx", ".sqlite3"):
                raise ValueError("Private file extension in runtime")
            count += 1
    return count


def build(root: Path, out: Path, sha: str):
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Expected full Git commit SHA")
    checked = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"],
                                      text=True).strip()
    if checked != sha:
        raise ValueError("GitHub workflow source SHA does not match checkout")
    standalone = root / "frontend/.next/standalone"
    static = root / "frontend/.next/static"
    if not (standalone / "server.js").is_file() or not static.is_dir():
        raise FileNotFoundError("Standalone Next build not complete")
    if not (root / "backend/staticfiles/admin").is_dir():
        raise FileNotFoundError("Django staticfiles were not collected")
    deps = root / "dist/python-deps"
    if not (deps / "django" / "__init__.py").is_file() or not (deps / "gunicorn" / "__init__.py").is_file():
        raise FileNotFoundError("GitHub-packaged Python runtime dependencies missing")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="icommand-runtime-") as temporary:
        stage = Path(temporary) / "payload"
        stage.mkdir()
        safe_copy(standalone, stage / "frontend")
        safe_copy(static, stage / "frontend/.next/static")
        public = root / "frontend/public"
        if public.is_dir():
            safe_copy(public, stage / "frontend/public")
        for name in ALLOWED_BACKEND:
            safe_copy(root / "backend" / name, stage / "backend" / name)
        safe_copy(deps, stage / "python-deps")
        manifest = {
            "schema_version": 1,
            "application": "icommand360",
            "source_sha": sha,
            "frontend_entry": "frontend/server.js",
            "backend_entry": "backend/config/wsgi.py",
            "backend_python": "3.11",
            "python_dependencies": "python-deps",
            "deployment": "github-built-runtime",
            "excludes": ["production database", "private attachments", "credentials",
                         ".env", "development dependencies", "build caches"],
        }
        (stage / "manifest.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")
        count = check_tree(stage)
        filename = f"icommand360-runtime-{sha}.tar.gz"
        bundle = out / filename
        with tarfile.open(bundle, "w:gz", compresslevel=6) as tar:
            # Include dotdirs .next; build platform is Linux (same as VPS).
            for path in sorted(stage.rglob("*")):
                tar.add(path, arcname=str(path.relative_to(stage)), recursive=False)
        digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
        (out / "SHA256SUMS").write_text(f"{digest}  {filename}\n")
        print(json.dumps({"source_sha": sha, "bundle": filename,
                          "bytes": bundle.stat().st_size, "files": count,
                          "sha256": digest}, sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args()
    build(args.root.resolve(), args.output.resolve(), args.sha)


if __name__ == "__main__":
    main()
