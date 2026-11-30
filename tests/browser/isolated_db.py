"""Fail closed before seeding or exercising a browser fixture."""
import os
import sys
from pathlib import Path


def assert_isolated_db():
    from django.conf import settings
    from django.db import connection
    if os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("CI","").lower()!="true" or os.environ.get("DJANGO_TESTING")!="1":
        raise SystemExit("Browser tests require the isolated GitHub runner.")
    cfg=settings.DATABASES["default"]
    if os.environ.get("IC_BROWSER_DB")=="postgresql":
        if (connection.vendor!="postgresql" or str(cfg["HOST"])!="127.0.0.1" or str(cfg["PORT"])!="55432"
                or cfg["NAME"]!="icommand_ci" or cfg["USER"]!="icommand_ci"
                or os.environ.get("DATABASE_URL")!="postgresql://icommand_ci:synthetic-runner-only@127.0.0.1:55432/icommand_ci"):
            raise SystemExit("Refusing non-disposable PostgreSQL configuration.")
        with connection.cursor() as cur:
            cur.execute("SELECT current_database(), current_user")
            if tuple(cur.fetchone())!=("icommand_ci","icommand_ci"):
                raise SystemExit("Unexpected PostgreSQL database identity.")
    else:
        if connection.vendor!="sqlite" or cfg["NAME"]==":memory:":
            raise SystemExit("Refusing non-disposable SQLite configuration.")
        if not Path(cfg["NAME"]).resolve().is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve()):
            raise SystemExit("Refusing database outside GitHub runner temp directory.")
    if settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS:
        raise SystemExit("Real-client evidence intake must remain closed.")


if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
    import django
    django.setup()
    assert_isolated_db()
    print("ISOLATED_BROWSER_DATABASE_GUARD_PASSED")
