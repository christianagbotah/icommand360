import os
from pathlib import Path
import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.getenv("DJANGO_DEBUG", "0") == "1"
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "development-only-not-for-deployment"
    elif os.getenv("DJANGO_TESTING") == "1":
        SECRET_KEY = "isolated-test-only"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required outside development/tests")
ALLOWED_HOSTS = [h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [x.strip() for x in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if x.strip()]
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "rest_framework", "django_filters", "operations",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [],
  "APP_DIRS": True, "OPTIONS": {"context_processors": [
    "django.template.context_processors.debug", "django.template.context_processors.request",
    "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages"]}}]
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {"default": dj_database_url.config(
    default=f"sqlite:///{BASE_DIR / 'local.sqlite3'}" if DEBUG or os.getenv("DJANGO_TESTING") == "1" else None,
    conn_max_age=60, conn_health_checks=True)}
if not DATABASES["default"]:
    raise ImproperlyConfigured("DATABASE_URL is required outside development/tests")
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Africa/Accra"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {"staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 30,
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.AnonRateThrottle", "rest_framework.throttling.UserRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"anon": "30/min", "user": "300/min"},
}
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = os.getenv("COOKIE_SECURE", "1") == "1"
CSRF_COOKIE_SECURE = os.getenv("COOKIE_SECURE", "1") == "1"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Invitations are deliberately disabled until a verified HTTPS portal and SMTP are configured.
IC_BRANCH_INVITES_ENABLED = os.getenv('IC_BRANCH_INVITES_ENABLED', '0') == '1'
IC_PORTAL_ORIGIN = os.getenv('IC_PORTAL_ORIGIN', '').rstrip('/')
EMAIL_BACKEND = os.getenv('IC_EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
EMAIL_HOST = os.getenv('IC_SMTP_HOST', '')
EMAIL_PORT = int(os.getenv('IC_SMTP_PORT', '587'))
EMAIL_HOST_USER = os.getenv('IC_SMTP_USERNAME', '')
EMAIL_HOST_PASSWORD = os.getenv('IC_SMTP_PASSWORD', '')
EMAIL_USE_TLS = os.getenv('IC_SMTP_TLS', '1') == '1'
EMAIL_TIMEOUT = 12
DEFAULT_FROM_EMAIL = os.getenv('IC_FROM_EMAIL', '')

# Internal incident-evidence storage. Never expose this path through a web route.
# Production installations may override the absolute path using IC_EVIDENCE_ROOT.
IC_EVIDENCE_ROOT = Path(os.getenv("IC_EVIDENCE_ROOT", str(BASE_DIR / "private-evidence"))).resolve()
IC_EVIDENCE_FILE_MAX_BYTES = 8 * 1024 * 1024
IC_EVIDENCE_GLOBAL_MAX_BYTES = 512 * 1024 * 1024

# Private evidence stays quarantined unless a properly configured scanner reports clean.
# Empty socket intentionally means scanning unavailable, never a clean verdict.
IC_EVIDENCE_CLAMD_SOCKET = os.getenv("IC_EVIDENCE_CLAMD_SOCKET", "")
IC_EVIDENCE_SCAN_TIMEOUT_SECONDS = 12
# Signature freshness is required for real-client evidence scanning. The
# unprivileged API only stats the metadata (signature DB files remain 0600).
IC_EVIDENCE_SIGNATURE_DIR = Path(os.getenv("IC_EVIDENCE_SIGNATURE_DIR", "/var/lib/clamav"))
IC_EVIDENCE_SIGNATURE_MAX_AGE_HOURS = 72
# Deliberate independent business approval gate: scanning alone is not enough
# for real-client evidence while off-VPS preservation and key escrow are absent.
IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS = (
    os.getenv("IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS", "0") == "1"
)

# Explicit opt-in only after approved site policy and independent device/key custody review.
IC_POST_PROOF_ENABLED = os.getenv("IC_POST_PROOF_ENABLED", "0") == "1"

# Explicit approval required before any client status release; evidence is never included.
IC_CLIENT_SERVICE_RELEASE_ENABLED = os.getenv("IC_CLIENT_SERVICE_RELEASE_ENABLED", "0") == "1"

# Browser-only optional location preview; no device positions are transmitted.
IC_LOCAL_LOCATION_PREVIEW_ENABLED = os.getenv("IC_LOCAL_LOCATION_PREVIEW_ENABLED", "0") == "1"

# Opt-in for admission of NEW capacity only; never a runtime access cutoff.
IC_TENANT_PROVISIONING_LIMITS_ENABLED = os.getenv("IC_TENANT_PROVISIONING_LIMITS_ENABLED", "0") == "1"

IC_CONTRACT_BILLING_SCHEDULER_ENABLED = os.getenv("IC_CONTRACT_BILLING_SCHEDULER_ENABLED", "0") == "1"

IC_RECEIVABLE_POSTING_ENABLED = os.getenv("IC_RECEIVABLE_POSTING_ENABLED", "0") == "1"

# Manual recruitment conversion remains disabled until organizational HR approval.
IC_RECRUITMENT_ACTIVATION_ENABLED = os.getenv("IC_RECRUITMENT_ACTIVATION_ENABLED", "0") == "1"
