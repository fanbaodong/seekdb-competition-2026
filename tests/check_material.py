"""Validate input and historical identity, not the organizer's hidden grader."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re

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


def strict_load(raw):
    return json.loads(raw.decode('utf-8'), object_pairs_hook=no_duplicates,
                      parse_constant=nonstandard)


def main():
    raw = (ROOT / 'agent/conversation.json').read_bytes()
    assert raw == (ROOT / 'conversation.json').read_bytes(), 'material copies differ'
    assert not raw.startswith(b'\xef\xbb\xbf'), 'unexpected UTF-8 BOM'
    data = strict_load(raw)
    assert isinstance(data, dict) and len(raw) <= 128 * 1024
    digest = hashlib.sha256(raw).hexdigest()
    expected_digest = ''.join(digest + '  ' + name + '\n'
                              for name in ('agent/conversation.json', 'conversation.json'))
    assert (ROOT / 'agent/material.sha256').read_bytes() == expected_digest.encode('ascii')
    spec = importlib.util.spec_from_file_location('material_packager', ROOT / 'agent/package_material.py')
    packager = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packager)
    expected, source, changes = packager.build_bytes()
    assert raw == expected, 'changes exceed the two declared context substitutions'
    old = strict_load(source)
    assert data['conversations'] == old['conversations']
    assert data['experiments'] == old['experiments']
    assert data['evidence_locations'] == old['evidence_locations']
    assert len(data['conversations']) == 13
    assert sum(m['role'] == 'user' for m in data['conversations']) == 4
    assert all(m.get('record_type') for m in data['conversations'])
    assert len(data['experiments']) == 5
    for experiment in data['experiments']:
        assert isinstance(experiment['output'], str)
        output = experiment['output'].encode('utf-8')
        strict_load(output)
        artifact = (ROOT / experiment['artifact']).read_bytes()
        assert hashlib.sha256(artifact).hexdigest() == experiment['sha256']
        assert strict_load(artifact) == strict_load(output)
    for evidence in data['evidence_locations']:
        value = data
        assert evidence['pointer'].startswith('/')
        for part in evidence['pointer'].split('/')[1:]:
            part = part.replace('~1', '/').replace('~0', '~')
            value = value[int(part)] if isinstance(value, list) else value[part]
        assert isinstance(value, str)
        assert 0 < len(evidence['exact_excerpt']) <= 240
        assert evidence['exact_excerpt'] in value
    sensitive_patterns = [
        rb'github_pat_', rb'gh[pousr]_[A-Za-z0-9]{20,}',
        rb'AKIA[A-Z0-9]{16}', rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
        rb'https?://[^\s/\"<>]+:[^\s/\"<>]+@',
    ]
    # Fail without echoing a possible secret.
    sensitive_count = sum(len(re.findall(pattern, raw)) for pattern in sensitive_patterns)
    assert sensitive_count == 0, 'possible embedded credential; do not print matching text'
    sizes = {f'ascii={ascii},indent={indent}': len(json.dumps(
        data, ensure_ascii=ascii, indent=indent, allow_nan=False).encode()) + 1
        for ascii in (False, True) for indent in (None, 2, 4)}
    assert max(sizes.values()) <= 128 * 1024
    print(json.dumps({
        'passed': True, 'bytes': len(raw), 'sha256': digest,
        'source_sha256': packager.SOURCE_SHA256,
        'changed_json_pointers': [c['pointer'] for c in changes],
        'all_other_bytes_unchanged': True,
        'historical_conversation_records_unchanged': 13,
        'user_records': 4, 'historical_experiments_unchanged': 5,
        'all_outputs_match_original_artifacts': True,
        'locally_supplied_pointers_checked': len(data['evidence_locations']),
        'serialization_sizes': sizes, 'sensitive_pattern_matches': sensitive_count,
        'does_not_validate_unknown_grader_report_or_platform_lock': True,
    }))


if __name__ == '__main__':
    main()
