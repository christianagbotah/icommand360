import base64
import uuid
from unittest import TestCase
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from operations.post_proof_crypto import challenge_message,verify_signature,decode_key


def enc(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class PostProofCryptoTests(TestCase):
    def test_canonical_signed_message_is_bound_to_all_fields(self):
        key=Ed25519PrivateKey.generate()
        public=enc(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw))
        fields=[uuid.uuid4(),1,2,3,4,1900000000]
        message=challenge_message(*fields)
        sig=enc(key.sign(message))
        self.assertTrue(verify_signature(public,sig,message))
        for i in range(len(fields)):
            altered=fields.copy();altered[i]=uuid.uuid4() if i==0 else altered[i]+1
            self.assertFalse(verify_signature(public,sig,challenge_message(*altered)))
        other=enc(Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw,PublicFormat.Raw))
        self.assertFalse(verify_signature(other,sig,message))

    def test_invalid_encoding_and_fields_fail_closed(self):
        for value in ("",None,"a"*42,"="*43,"a"*1000,"A"*42+"B"):
            with self.subTest(value=value),self.assertRaises(ValueError):decode_key(value,32)
        for value in (0,True,-1,2**63):
            with self.assertRaises(ValueError):challenge_message(uuid.uuid4(),value,1,1,1,1900000000)
        self.assertFalse(verify_signature("A"*43,"not a signature",b"test"))
