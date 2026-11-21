"""Authenticated encryption for original supplier bank statement evidence.

AES-256-GCM provides at-rest confidentiality and authenticated integrity,
using an environment-provided keyring, separate from the PostgreSQL data.
The hash of the original *plaintext* CSV remains searchable for duplicate
detection. Never return raw CSV, decrypted data or encryption keys from APIs.
"""
import base64
import hashlib
import hmac
import os
import re

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.core.exceptions import ImproperlyConfigured


PREFIX = b"ICB1:"
KEY_ID = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
MAX_CSV_BYTES = 262144


class EvidenceIntegrityError(ValueError):
    """The encrypted evidence, its source metadata, or its original hash is invalid."""


def _keyring(config=None):
    """The first key is active for writes; previous keys decrypt old records."""
    configuration = os.environ.get("IC_BANK_EVIDENCE_KEYS", "") if config is None else config
    if not configuration.strip() and os.environ.get("DJANGO_TESTING") == "1":
        # No production fallback. Test-only isolated non-secret key; nonce is still random.
        configuration = "isolated:" + base64.urlsafe_b64encode(
            hashlib.sha256(b"iCommand360-ONLY-for-DJANGO_TESTING-bank-evidence").digest()
        ).decode("ascii")
    if not configuration.strip():
        raise ImproperlyConfigured(
            "IC_BANK_EVIDENCE_KEYS must contain a separately backed-up 32-byte bank-evidence key."
        )
    keys = {}
    for chunk in configuration.split(","):
        try:
            identifier, encoded = chunk.strip().split(":", 1)
        except ValueError as error:
            raise ImproperlyConfigured("Invalid bank evidence keyring format.") from error
        if not KEY_ID.fullmatch(identifier) or identifier in keys:
            raise ImproperlyConfigured("Bank evidence key IDs must be unique, short and alphanumeric.")
        try:
            decoded = base64.b64decode(encoded, altchars=b"-_", validate=True)
        except (ValueError, base64.binascii.Error) as error:
            raise ImproperlyConfigured("Invalid bank evidence key encoding.") from error
        if len(decoded) != 32:
            raise ImproperlyConfigured("Each bank evidence encryption key must be exactly 32 bytes.")
        keys[identifier] = decoded
    return keys


def keyring_status(config=None):
    """Status only; never reveal encryption secrets or raw evidence."""
    keys = _keyring(config)
    return {"active_key_id": next(iter(keys)), "available_key_ids": tuple(keys)}


def _aad(organisation_id, branch_id, bank_account_id, sha256):
    if not re.fullmatch(r"[0-9a-f]{64}", str(sha256)):
        raise EvidenceIntegrityError("The original bank evidence SHA-256 is invalid.")
    for pk in (organisation_id, branch_id, bank_account_id):
        if not isinstance(pk, int) or pk < 1:
            raise EvidenceIntegrityError("Bank evidence has invalid ownership metadata.")
    return (
        f"icommand360-bank-evidence-v1:{organisation_id}:{branch_id}:{bank_account_id}:{sha256}"
    ).encode("ascii")


def encrypt_evidence(raw, organisation_id, branch_id, bank_account_id, sha256):
    """Encrypt original source bytes before any PostgreSQL write."""
    plaintext = bytes(raw)
    if not plaintext or len(plaintext) > MAX_CSV_BYTES:
        raise EvidenceIntegrityError("The bank statement must be nonempty and at most 256 KiB.")
    if not hmac.compare_digest(hashlib.sha256(plaintext).hexdigest(), str(sha256)):
        raise EvidenceIntegrityError("Original statement checksum does not match evidence bytes.")
    aad = _aad(organisation_id, branch_id, bank_account_id, sha256)
    keys = _keyring()
    key_id = next(iter(keys))
    nonce = os.urandom(12)
    encrypted = AESGCM(keys[key_id]).encrypt(nonce, plaintext, aad)
    return PREFIX + key_id.encode("ascii") + b":" + nonce + encrypted


def evidence_key_id(payload):
    value = bytes(payload)
    if not value.startswith(PREFIX):
        raise EvidenceIntegrityError("Original bank statement evidence is not encrypted.")
    try:
        key_identifier, encrypted = value[len(PREFIX):].split(b":", 1)
        name = key_identifier.decode("ascii")
    except (ValueError, UnicodeDecodeError) as error:
        raise EvidenceIntegrityError("Bank statement encryption envelope is malformed.") from error
    if not KEY_ID.fullmatch(name) or len(encrypted) < 12 + 16 + 1:
        raise EvidenceIntegrityError("Bank statement encryption envelope is damaged.")
    return name


def decrypt_evidence(blob, organisation_id, branch_id, bank_account_id, sha256):
    """Strictly encrypted-only: no implicit acceptance of legacy plaintext."""
    payload = bytes(blob)
    identifier = evidence_key_id(payload)
    keys = _keyring()
    if identifier not in keys:
        raise ImproperlyConfigured(
            "Bank statement decryption key is unavailable; restore the original key securely."
        )
    envelope = payload[len(PREFIX) + len(identifier) + 1:]
    aad = _aad(organisation_id, branch_id, bank_account_id, sha256)
    try:
        plaintext = AESGCM(keys[identifier]).decrypt(envelope[:12], envelope[12:], aad)
    except (ValueError, InvalidTag) as error:
        raise EvidenceIntegrityError(
            "Encrypted bank evidence failed authenticated integrity verification."
        ) from error
    if not plaintext or len(plaintext) > MAX_CSV_BYTES or not hmac.compare_digest(
        hashlib.sha256(plaintext).hexdigest(), str(sha256)
    ):
        raise EvidenceIntegrityError("Original bank evidence failed its SHA-256 verification.")
    return plaintext


def verify_statement(statement):
    """Fail closed if evidence is plaintext, encrypted with the wrong key, or altered."""
    return decrypt_evidence(
        statement.raw_csv, statement.organisation_id,
        statement.branch_id, statement.bank_account_id, statement.sha256,
    )
