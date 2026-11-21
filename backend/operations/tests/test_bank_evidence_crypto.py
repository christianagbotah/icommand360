"""Fail-closed AES-GCM, keyring rotation and metadata-bound bank evidence tests."""
import base64
import hashlib
import os
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from operations.bank_evidence_crypto import (
    EvidenceIntegrityError, _keyring, decrypt_evidence, encrypt_evidence,
    evidence_key_id, keyring_status,
)


def key_config(name, key):
    return name + ":" + base64.urlsafe_b64encode(key).decode("ascii")


class BankEvidenceCryptoTests(SimpleTestCase):
    RAW = (
        b"transaction_ref,posted_on,direction,amount,description\n"
        b"BANK-TXN-001,2026-11-20,debit,50.00,Transfer REMIT-TEST-001 supplier settlement\n"
    )

    def setUp(self):
        self.digest = hashlib.sha256(self.RAW).hexdigest()
        self.metadata = (1, 2, 3, self.digest)

    def test_aes_gcm_ciphertext_does_not_expose_original_transaction_data(self):
        stored = encrypt_evidence(self.RAW, *self.metadata)
        self.assertTrue(stored.startswith(b"ICB1:"))
        self.assertNotIn(b"BANK-TXN-001", stored)
        self.assertNotIn(b"REMIT-TEST-001", stored)
        self.assertEqual(decrypt_evidence(stored, *self.metadata), self.RAW)

    def test_encryption_uses_distinct_random_nonces(self):
        first = encrypt_evidence(self.RAW, *self.metadata)
        second = encrypt_evidence(self.RAW, *self.metadata)
        self.assertNotEqual(first, second)
        self.assertEqual(decrypt_evidence(first, *self.metadata), self.RAW)
        self.assertEqual(decrypt_evidence(second, *self.metadata), self.RAW)

    def test_ciphertext_tampering_is_rejected(self):
        stored = encrypt_evidence(self.RAW, *self.metadata)
        damaged = stored[:-1] + bytes([stored[-1] ^ 1])
        with self.assertRaises(EvidenceIntegrityError):
            decrypt_evidence(damaged, *self.metadata)
        with self.assertRaises(EvidenceIntegrityError):
            decrypt_evidence(stored[:20], *self.metadata)

    def test_company_branch_bank_account_and_hash_are_authenticated_metadata(self):
        stored = encrypt_evidence(self.RAW, *self.metadata)
        for metadata in (
            (2, 2, 3, self.digest),
            (1, 3, 3, self.digest),
            (1, 2, 4, self.digest),
            (1, 2, 3, "0" * 64),
        ):
            with self.subTest(metadata=metadata[:3]):
                with self.assertRaises(EvidenceIntegrityError):
                    decrypt_evidence(stored, *metadata)

    def test_plaintext_fallback_is_never_accepted_for_settlement(self):
        with self.assertRaises(EvidenceIntegrityError):
            decrypt_evidence(self.RAW, *self.metadata)
        with self.assertRaises(EvidenceIntegrityError):
            evidence_key_id(self.RAW)

    def test_wrong_original_checksum_is_blocked_before_encryption(self):
        with self.assertRaises(EvidenceIntegrityError):
            encrypt_evidence(self.RAW, 1, 2, 3, "0" * 64)

    def test_reject_empty_oversized_or_invalid_metadata(self):
        with self.assertRaises(EvidenceIntegrityError):
            encrypt_evidence(b"", *self.metadata)
        with self.assertRaises(EvidenceIntegrityError):
            encrypt_evidence(b"x" * 262145, *self.metadata)
        for params in ((0, 2, 3, self.digest), (1, 0, 3, self.digest)):
            with self.assertRaises(EvidenceIntegrityError):
                encrypt_evidence(self.RAW, *params)

    def test_key_rotation_retains_ability_to_read_previous_ciphertexts(self):
        old = key_config("old2026", b"a" * 32)
        new = key_config("current2027", b"b" * 32)
        with patch.dict(os.environ, {"IC_BANK_EVIDENCE_KEYS": old}):
            old_ciphertext = encrypt_evidence(self.RAW, *self.metadata)
            self.assertEqual(evidence_key_id(old_ciphertext), "old2026")
        with patch.dict(os.environ, {"IC_BANK_EVIDENCE_KEYS": new + "," + old}):
            self.assertEqual(decrypt_evidence(old_ciphertext, *self.metadata), self.RAW)
            current = encrypt_evidence(self.RAW, *self.metadata)
            self.assertEqual(evidence_key_id(current), "current2027")
            self.assertEqual(keyring_status()["available_key_ids"], ("current2027", "old2026"))
        with patch.dict(os.environ, {"IC_BANK_EVIDENCE_KEYS": new}):
            with self.assertRaises(ImproperlyConfigured):
                decrypt_evidence(old_ciphertext, *self.metadata)
            self.assertEqual(decrypt_evidence(current, *self.metadata), self.RAW)

    def test_invalid_secret_encodings_and_reused_key_identifiers_fail_closed(self):
        for config in (
            "badformat", "invalid:AAA", "duplicate:INVALID!!",
            key_config("dup", b"a" * 32) + "," + key_config("dup", b"b" * 32),
        ):
            with self.subTest(config=config[:10]):
                with self.assertRaises(ImproperlyConfigured):
                    _keyring(config)

    def test_absent_encryption_key_never_falls_back_in_deployment(self):
        with patch.dict(
            os.environ, {"DJANGO_TESTING": "0", "IC_BANK_EVIDENCE_KEYS": ""}
        ):
            with self.assertRaises(ImproperlyConfigured):
                _keyring()
            with self.assertRaises(ImproperlyConfigured):
                encrypt_evidence(self.RAW, *self.metadata)
