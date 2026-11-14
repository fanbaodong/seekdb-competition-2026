"""Synchronize the current canonical material; never restore an older fixture.

This is a local packaging helper, not the organizer's evaluator. It creates no
extra evidence, manifest, evaluation report, or score.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATHS = ('agent/conversation.json', 'conversation.json')


def no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def nonstandard(value):
    raise ValueError('nonstandard JSON constant')


def build_bytes():
    raw = (ROOT / PATHS[0]).read_bytes()
    if raw.startswith(b'\xef\xbb\xbf') or len(raw) > 128 * 1024:
        raise ValueError('material encoding or size is invalid')
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=no_duplicates,
                      parse_constant=nonstandard)
    if not isinstance(data, dict):
        raise ValueError('material must be a JSON object')
    return raw


def build():
    raw = build_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    (ROOT / PATHS[1]).write_bytes(raw)
    (ROOT / 'agent/material.sha256').write_bytes(''.join(
        digest + '  ' + path + '\n' for path in PATHS).encode('ascii'))
    print(json.dumps({'bytes': len(raw), 'sha256': digest,
                      'canonical_unchanged': True,
                      'official_grader_run': False}))


if __name__ == '__main__':
    build()
