import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid

spec = importlib.util.spec_from_file_location('signer', Path(__file__).with_name('post-proof-signer.py'))
signer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(signer)
from operations.post_proof_crypto import challenge_message, verify_signature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


class OfflineSignerTests(unittest.TestCase):
    def setUp(self):
        self.now = 1900000000
        self.identifier = uuid.uuid4()
        self.raw = challenge_message(self.identifier, 1, 2, 3, 4, self.now + 120)
        self.key = Ed25519PrivateKey.generate()

    def test_response_verifies_against_server_canonical_message(self):
        result = json.loads(signer.sign_response(self.key, self.raw+b'\n', 1, 3, self.now))
        public = signer.enc(self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
        self.assertEqual(result['challenge'], str(self.identifier))
        self.assertEqual(result['domain'], signer.RESPONSE_DOMAIN)
        self.assertTrue(verify_signature(public, result['signature'], self.raw))
        self.assertFalse(verify_signature(public, result['signature'], self.raw+b' '))

    def test_mismatched_pairing_expiry_and_noncanonical_message_refused(self):
        for raw, device, site, now in (
            (self.raw, 2, 3, self.now), (self.raw, 1, 4, self.now),
            (self.raw, 1, 3, self.now+120), (self.raw, 1, 3, self.now-1),
            (self.raw+b' ', 1, 3, self.now), (b' '*513, 1, 3, self.now),
            (b'{}', 1, 3, self.now), (self.raw.replace(b'"device":1', b'"device":1,"device":1'), 1, 3, self.now),
        ):
            with self.subTest(raw=raw, device=device, site=site, now=now), self.assertRaises(ValueError):
                signer.sign_response(self.key, raw, device, site, now)

    def test_key_creation_is_private_non_overwriting_and_encrypted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'verifier.pem'
            password = b'synthetic-key-password'
            public = signer.create_key(path, password)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            raw = path.read_bytes()
            self.assertIn(b'ENCRYPTED PRIVATE KEY', raw)
            with self.assertRaises(FileExistsError): signer.create_key(path, password)
            self.assertEqual(path.read_bytes(), raw)
            with self.assertRaises(ValueError): signer.read_key(path, b'wrong-password')
            key = signer.read_key(path, password)
            self.assertEqual(signer.enc(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)), public)
            path.chmod(0o644)
            with self.assertRaises(ValueError): signer.read_key(path, password)
            path.chmod(0o600)
            alias = Path(tmp)/'alias.pem'; os.link(path, alias)
            with self.assertRaises(ValueError): signer.read_key(path, password)
            alias.unlink(); alias.symlink_to(path)
            with self.assertRaises(OSError): signer.read_key(alias, password)


if __name__ == '__main__':
    unittest.main()
