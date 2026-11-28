"""Canonical single-use post challenge message; no location or device fingerprint."""
import base64
import binascii
import json
import re
import uuid
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DOMAIN="icommand360.post-proof.v1"


def decode_key(value,size):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_-]+",value) or len(value)>100:
        raise ValueError("Invalid base64url value.")
    try:
        raw=base64.b64decode(value+"="*(-len(value)%4),altchars=b"-_",validate=True)
    except (ValueError,binascii.Error) as exc:
        raise ValueError("Invalid base64url value.") from exc
    if len(raw)!=size or base64.urlsafe_b64encode(raw).decode().rstrip("=")!=value:
        raise ValueError("Incorrect length or non-canonical encoding.")
    return raw


def public_key(value):
    return Ed25519PublicKey.from_public_bytes(decode_key(value,32))


def challenge_message(challenge,device,visit,site,officer,expires):
    identifier=uuid.UUID(str(challenge))
    if identifier.version!=4 or str(identifier)!=str(challenge):
        raise ValueError("Invalid challenge.")
    if any(type(v) is not int or not 0<v<2**63 for v in (device,visit,site,officer,expires)):
        raise ValueError("Invalid challenge fields.")
    return json.dumps({"domain":DOMAIN,"challenge":str(identifier),"device":device,
        "visit":visit,"site":site,"officer":officer,"expires":expires},
        sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")


def verify_signature(key,signature,message):
    try:
        public_key(key).verify(decode_key(signature,64),message)
    except (ValueError,InvalidSignature):
        return False
    return True
