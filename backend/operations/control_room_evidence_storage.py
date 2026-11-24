"""Private, checksum-verified attachment storage for the control-room evidence vault.

No Django static/media route is used. File downloads must pass the access-
controlled evidence API and never expose private storage keys.
"""
import hashlib
import os
import re
import shutil
import stat
import uuid
from pathlib import Path

from django.conf import settings
from rest_framework.exceptions import ValidationError
from django.db.models import Sum

from .models import IncidentEvidence


FILE_TYPES = (
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"%PDF-", "application/pdf", ".pdf"),
)
EXTENSIONS = {
    "image/jpeg": {".jpg", ".jpeg"},
    "image/png": {".png"},
    "image/webp": {".webp"},
    "application/pdf": {".pdf"},
}


def _root():
    root = Path(settings.IC_EVIDENCE_ROOT).resolve()
    if not root.is_absolute():
        raise ValidationError("Evidence storage is misconfigured.")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # mode=0700 on mkdir does not repair an existing directory.
    # Ensure a previously created root cannot remain group/world accessible.
    root.chmod(0o700)
    return root


def _sniff(prefix, filename):
    original_extension=Path(filename).suffix.lower()
    for signature, mime, suffix in FILE_TYPES:
        if prefix.startswith(signature):
            if original_extension not in EXTENSIONS[mime]:
                raise ValidationError("File extension does not match its detected content.")
            return mime, suffix
    if len(prefix) >= 12 and prefix[:4] == b"RIFF" and prefix[8:12] == b"WEBP":
        if original_extension not in EXTENSIONS["image/webp"]:
            raise ValidationError("File extension does not match WebP content.")
        return "image/webp", ".webp"
    raise ValidationError("Unsupported file. Upload a JPEG, PNG, WebP or PDF.")


def store_evidence(upload, case, kind):
    if not upload or not getattr(upload, "name", None):
        raise ValidationError({"file": "Attach one supported photo or PDF document."})
    if not hasattr(upload, "chunks") or not hasattr(upload, "seek"):
        raise ValidationError({"file": "Invalid uploaded file."})
    name = str(upload.name)
    safe_name = re.sub(r"[^\w.\- ]", "_", Path(name.replace("\\", "/")).name)
    safe_name = safe_name.lstrip(" .")[:160] or "evidence"
    stated_size=getattr(upload, "size", None)
    max_bytes=settings.IC_EVIDENCE_FILE_MAX_BYTES
    if not isinstance(stated_size, int) or stated_size < 1 or stated_size > max_bytes:
        raise ValidationError({"file": "Each attachment must be between 1 byte and 8 MB."})
    upload.seek(0)
    prefix=upload.read(32)
    upload.seek(0)
    mime, extension = _sniff(prefix, name)
    if kind == IncidentEvidence.Kind.PHOTO and not mime.startswith("image/"):
        raise ValidationError({"file": "Photo evidence must be JPEG, PNG or WebP."})
    if kind == IncidentEvidence.Kind.DOCUMENT and mime != "application/pdf":
        raise ValidationError({"file": "Document evidence must be PDF."})
    used=IncidentEvidence.objects.exclude(storage_key__isnull=True).aggregate(
        amount=Sum("byte_size")
    )["amount"] or 0
    if used + stated_size > settings.IC_EVIDENCE_GLOBAL_MAX_BYTES:
        raise ValidationError({"file": "Private evidence storage quota reached; contact an administrator."})

    root = _root()
    if shutil.disk_usage(root).free < 2 * 1024**3 + stated_size:
        raise ValidationError({"file": "Evidence uploads are temporarily disabled due to low server storage."})
    # Location is server-generated and contains no input-provided path segments.
    key=f"{case.incident.organisation_id}/{case.incident.branch_id}/{case.pk}/{uuid.uuid4().hex}{extension}"
    path=root / key
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # pathlib.mkdir(parents=True) creates intermediate levels with default
    # permissions. Explicitly narrow EACH organisation/branch/case directory.
    directory=path.parent
    while directory != root:
        if directory.is_symlink() or not directory.is_dir():
            raise ValidationError("Unsafe private evidence directory.")
        directory.chmod(0o700)
        directory=directory.parent
    digest=hashlib.sha256()
    count=0
    fd=None
    try:
        fd=os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as out:
            fd=None
            for chunk in upload.chunks():
                if not isinstance(chunk, bytes):
                    raise ValidationError({"file": "The attachment contains invalid bytes."})
                count+=len(chunk)
                if count > max_bytes:
                    raise ValidationError({"file": "Attachment exceeded the 8 MB limit."})
                out.write(chunk)
                digest.update(chunk)
            if not count:
                raise ValidationError({"file": "Attachment cannot be empty."})
            out.flush()
            os.fsync(out.fileno())
    except Exception:
        if fd is not None:
            os.close(fd)
        path.unlink(missing_ok=True)
        raise
    return {
        "storage_key": key,
        "original_filename": safe_name,
        "mime_type": mime,
        "byte_size": count,
        "sha256": digest.hexdigest(),
    }


def remove_staged_evidence(key):
    if not key:
        return
    file = _root() / key
    file.unlink(missing_ok=True)


def verified_open(item):
    """Check bytes against the intake digest before returning the file handle."""
    key=item.storage_key
    if not key or Path(key).is_absolute() or ".." in Path(key).parts:
        raise ValidationError("Evidence attachment path is invalid.")
    root=_root()
    original=root/key
    path=original.resolve()
    if not path.is_relative_to(root) or original.is_symlink() or not path.is_file():
        raise ValidationError("Evidence attachment unavailable.")
    try:
        fd=os.open(str(original),os.O_RDONLY | getattr(os,"O_NOFOLLOW",0))
    except OSError:
        raise ValidationError("Evidence attachment unavailable.")
    source=os.fdopen(fd,"rb")
    try:
        info=os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != item.byte_size:
            raise ValidationError("Evidence integrity verification failed. Contact an administrator.")
        digest=hashlib.sha256()
        while chunk:=source.read(128*1024):
            digest.update(chunk)
        if digest.hexdigest()!=item.sha256:
            raise ValidationError("Evidence integrity verification failed. Contact an administrator.")
        source.seek(0)
        return source
    except Exception:
        source.close()
        raise
