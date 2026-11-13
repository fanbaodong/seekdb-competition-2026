"""Local input checks, not an implementation of the organizer's Agent grader."""
import hashlib
import importlib.util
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
    assert len(data['conversations']) == 13
    assert sum(m['role'] == 'user' for m in data['conversations']) == 4
    assert sum(m['source_kind'] == 'actual_agent_question' for m in data['conversations']) == 4
    assert sum(m['source_kind'] == 'agent_result_annotation_not_verbatim_chat' for m in data['conversations']) == 5
    assert all(m.get('record_type') for m in data['conversations'])
    assert len(data['experiments']) == 5
    # Verify that each selected result comes from the historical raw artifact.
    spec = importlib.util.spec_from_file_location('material_packager', ROOT/'agent/package_material.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected_data, _, _ = module.build_data()
    assert data == expected_data, 'material differs from the declared authentic selection'
    for experiment in data['experiments']:
        assert isinstance(experiment['output'], str)
        json.loads(experiment['output'], object_pairs_hook=no_duplicates,
                   parse_constant=nonstandard)
    for evidence in data.get('evidence_locations', []):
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
    assert max(sizes.values()) < 50000
    print(json.dumps({'passed': True, 'bytes': len(raw), 'sha256': digest,
                      'serialization_sizes': sizes, 'conversation_contents_unchanged': 13,
                      'user_records': 4, 'actual_questions': 4, 'agent_annotations': 5,
                      'experiments': 5, 'all_selected_outputs_match_original_artifacts': True,
                      'locally_supplied_pointers_checked': len(data.get('evidence_locations', [])),
                      'does_not_validate_unknown_grader_report_or_platform_lock': True}))


if __name__ == '__main__':
    main()
