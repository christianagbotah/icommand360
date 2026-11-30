"""Bind the reviewed additive plan to exact ordered migration blob identities."""
import hashlib
import json
import re


def digest_plan(baseline, chain, pins, pending):
    chain = tuple(chain)
    pending = tuple(pending)
    if not chain or not any(pending == chain[index:] for index in range(len(chain) + 1)):
        raise ValueError('Expected an exact forward migration suffix.')
    nodes = (baseline, *chain)
    if len(set(nodes)) != len(nodes) or set(pins) != set(nodes):
        raise ValueError('Migration identities do not match the reviewed chain.')
    if any(not re.fullmatch(r'[a-f0-9]{40}', pins[node]) for node in nodes):
        raise ValueError('Invalid reviewed migration blob identity.')
    data = {'baseline': baseline, 'target': chain[-1], 'pending': pending,
            'pins': [(node, pins[node]) for node in nodes]}
    raw = json.dumps(data, separators=(',', ':'), sort_keys=True, ensure_ascii=True).encode('ascii')
    return hashlib.sha256(raw).hexdigest()
