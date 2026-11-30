#!/usr/bin/env python3
"""Offline signer for a separately approved Linux verifier device. No network I/O."""
import argparse
import base64
import getpass
import json
import os
from pathlib import Path
import stat
import sys
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption, Encoding, PrivateFormat, PublicFormat, load_pem_private_key,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from operations.post_proof_crypto import DOMAIN, challenge_message

RESPONSE_DOMAIN = 'icommand360.post-proof.response.v1'
FIELDS = {'domain', 'challenge', 'device', 'visit', 'site', 'officer', 'expires'}


def enc(raw):
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def read_challenge(raw, device, site, now):
    if not isinstance(raw, bytes) or len(raw) > 512:
        raise ValueError('Invalid challenge size.')
    raw = raw.rstrip(b'\r\n')
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ValueError('Invalid challenge JSON.') from exc
    if not isinstance(data, dict) or set(data) != FIELDS or data['domain'] != DOMAIN:
        raise ValueError('Invalid challenge domain or fields.')
    expected = challenge_message(*(data[k] for k in ('challenge', 'device', 'visit', 'site', 'officer', 'expires')))
    if raw != expected:
        raise ValueError('Challenge is not in the canonical server format.')
    if type(device) is not int or type(site) is not int or data['device'] != device or data['site'] != site:
        raise ValueError('Challenge does not match the independently configured device and site.')
    if not now < data['expires'] <= now + 120:
        raise ValueError('Challenge expired or outside the two-minute signing window.')
    return data, expected


def sign_response(key, raw, device, site, now):
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError('An Ed25519 private key is required.')
    data, message = read_challenge(raw, device, site, now)
    return json.dumps({'domain': RESPONSE_DOMAIN, 'challenge': data['challenge'],
                       'signature': enc(key.sign(message))}, sort_keys=True, separators=(',', ':'))


def read_key(path, password):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1 or not 0 < info.st_size <= 8192):
            raise ValueError('Private key must be a single owner-only regular file.')
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise ValueError('Private key exceeds the size limit.')
    key = load_pem_private_key(raw, password=password)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError('Private key is not Ed25519.')
    return key


def create_key(path, password):
    if not isinstance(password, bytes) or not 12 <= len(password) <= 256:
        raise ValueError('Use a private key passphrase of 12–256 bytes.')
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, BestAvailableEncryption(password))
    # Exclusive creation: never replace an existing key or follow a symlink.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'wb') as stream:
        stream.write(pem)
        stream.flush()
        os.fsync(stream.fileno())
    return enc(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    new = commands.add_parser('keygen')
    new.add_argument('--key', type=Path, required=True)
    sign = commands.add_parser('sign')
    sign.add_argument('--key', type=Path, required=True)
    sign.add_argument('--device', type=int, required=True)
    sign.add_argument('--site', type=int, required=True)
    sign.add_argument('--challenge', type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != 'linux' or not sys.stdin.isatty():
        raise SystemExit('Use an interactive, separately approved Linux verifier device.')
    try:
        if args.command == 'keygen':
            password = getpass.getpass('New local private-key passphrase: ').encode('utf-8')
            if password != getpass.getpass('Repeat passphrase: ').encode('utf-8'):
                raise ValueError('Passphrases do not match.')
            print(create_key(args.key, password))
        else:
            with args.challenge.open('rb') as stream:
                raw = stream.read(513)
            data, _ = read_challenge(raw, args.device, args.site, int(time.time()))
            print('Device:', data['device'], 'Site:', data['site'], 'Visit:', data['visit'], 'Officer ID:', data['officer'])
            if input('Confirm independently approved local signing (type SIGN): ') != 'SIGN':
                raise ValueError('Signing cancelled.')
            password = getpass.getpass('Local private-key passphrase: ').encode('utf-8')
            key = read_key(args.key, password)
            # Recheck the expiry after human review and key unlock.
            print(sign_response(key, raw, args.device, args.site, int(time.time())))
    except (ValueError, OSError, TypeError) as exc:
        raise SystemExit('Signing refused; check local key, pairing, clock and challenge.') from exc


if __name__ == '__main__':
    main()
