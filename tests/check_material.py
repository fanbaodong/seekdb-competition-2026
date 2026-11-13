"""Local input checks, not an implementation of the organizer's Agent grader."""
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key: ' + key)
        result[key] = value
    return result


def nonstandard(value):
    raise ValueError('nonstandard JSON constant: ' + value)


def main():
    raw = (ROOT / 'agent/conversation.json').read_bytes()
    assert raw == (ROOT / 'conversation.json').read_bytes(), 'material copies differ'
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=no_duplicates,
                      parse_constant=nonstandard)
    assert isinstance(data, dict) and len(raw) <= 128 * 1024
    digest = hashlib.sha256(raw).hexdigest()
    expected = ''.join(digest + '  ' + name + '\n'
                       for name in ('agent/conversation.json', 'conversation.json'))
    assert (ROOT / 'agent/material.sha256').read_text() == expected
    source = data['scope']['source_commit']
    old = json.loads(subprocess.check_output(
        ['git', 'show', source + ':agent/conversation.json'], cwd=ROOT))
    fields = lambda m: (m['id'], m['role'], m['content'])
    assert list(map(fields, data['conversations'])) == list(map(fields, old['conversations']))
    assert len(data['conversations']) == 45
    assert sum(m['role'] == 'user' for m in data['conversations']) == 15
    assert len(data['experiments']) == 21
    for experiment in data['experiments']:
        assert isinstance(experiment['output'], str)
        json.loads(experiment['output'], object_pairs_hook=no_duplicates,
                   parse_constant=nonstandard)
    for evidence in data['evidence_locations']:
        value = data
        assert evidence['pointer'].startswith('/')
        for part in evidence['pointer'].split('/')[1:]:
            part = part.replace('~1', '/').replace('~0', '~')
            value = value[int(part)] if isinstance(value, list) else value[part]
        assert isinstance(value, str)
        assert 0 < len(evidence['exact_excerpt']) <= 240
        assert evidence['exact_excerpt'] in value
    sizes = {f'ascii={ascii},indent={indent}': len(json.dumps(
        data, ensure_ascii=ascii, indent=indent, allow_nan=False).encode()) + 1
        for ascii in (False, True) for indent in (None, 2, 4)}
    assert max(sizes.values()) < 120000
    print(json.dumps({'passed': True, 'bytes': len(raw), 'sha256': digest,
                      'serialization_sizes': sizes, 'conversation_contents_unchanged': 45,
                      'user_records': 15, 'experiments': 21,
                      'locally_supplied_pointers_checked': len(data['evidence_locations']),
                      'does_not_validate_unknown_grader_report_or_platform_lock': True}))


if __name__ == '__main__':
    main()
