"""Compare immutable material inputs; no network calls or official scoring."""
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'docs/artifacts/material-audit-20261113c'
COMMITS = [
    ('3b090c3bfda60f22d9e58b86e6e7d255d32814e6', 'valid', 0),
    ('053891820923d4b7f015fadbab747625599b09eb', 'valid', 1.5),
    ('c4936141c7c308bfd8f82f4bcee22e3762e6dc5d', 'invalid_or_review', None),
    ('0ae4a164d73bfd9b98b27dc05395018bfae399a8', 'invalid_or_review', None),
    ('65528018bb2a5f761a317fe764f75a4b17d8fdc3', 'invalid_or_review', None),
]
SENSITIVE = [rb'github_pat_', rb'gh[pousr]_[A-Za-z0-9]{20,}',
             rb'AKIA[A-Z0-9]{16}', rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
             rb'https?://[^\s/\"<>]+:[^\s/\"<>]+@']


def git_file(commit, path):
    return subprocess.check_output(['git', 'show', commit + ':' + path], cwd=ROOT)


def strict(raw):
    def pairs(items):
        out = {}
        for key, value in items:
            assert key not in out, 'duplicate JSON key'
            out[key] = value
        return out
    def invalid(value):
        raise ValueError('nonstandard JSON number')
    return json.loads(raw.decode('utf-8'), object_pairs_hook=pairs, parse_constant=invalid)


def differences(a, b, path=''):
    if type(a) is not type(b):
        return [path]
    if isinstance(a, dict):
        out = []
        for key in dict.fromkeys([*a, *b]):
            ptr = path + '/' + key.replace('~', '~0').replace('/', '~1')
            out.extend([ptr] if key not in a or key not in b else differences(a[key], b[key], ptr))
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [path]
        return [p for i, (x, y) in enumerate(zip(a, b)) for p in differences(x, y, path + '/' + str(i))]
    return [] if a == b else [path]


def main():
    records = []
    documents = {}
    for commit, state, score in COMMITS:
        raw = git_file(commit, 'agent/conversation.json')
        data = strict(raw)
        assert isinstance(data, dict) and len(raw) <= 128 * 1024
        sha = hashlib.sha256(raw).hexdigest()
        expected = ''.join(sha + '  ' + p + '\n' for p in ('agent/conversation.json', 'conversation.json'))
        assert raw == git_file(commit, 'conversation.json')
        assert git_file(commit, 'agent/material.sha256') == expected.encode('ascii')
        pointers = []
        for evidence in data.get('evidence_locations', []):
            target = data
            for token in evidence['pointer'].split('/')[1:]:
                token = token.replace('~1', '/').replace('~0', '~')
                target = target[int(token)] if isinstance(target, list) else target[token]
            assert isinstance(target, str) and 0 < len(evidence['exact_excerpt']) <= 240
            assert evidence['exact_excerpt'] in target
            pointers.append(evidence['pointer'])
        sensitive_count = sum(len(re.findall(p, raw)) for p in SENSITIVE)
        assert sensitive_count == 0, 'possible embedded credential; matching text suppressed'
        records.append({
            'commit': commit, 'reported_status_source': 'participant platform feedback',
            'reported_status': state, 'reported_ap_raw': score,
            'bytes': len(raw), 'sha256': sha, 'strict_json': True, 'top_level_object': True,
            'within_128_kib': True, 'default_path_exists': True,
            'root_mirror_equal': True, 'local_digest_file_matches': True,
            'utf8_bom': raw.startswith(b'\xef\xbb\xbf'),
            'cr_count': raw.count(b'\r'), 'physical_line_count': len(raw.splitlines()),
            'max_line_bytes': max(map(len, raw.splitlines())),
            'schema': data.get('schema'), 'top_level_keys': list(data),
            'conversation_count': len(data.get('conversations', [])),
            'user_count': sum(m['role'] == 'user' for m in data.get('conversations', [])),
            'experiments_count': len(data.get('experiments', [])),
            'locally_supplied_pointers_validated': pointers,
            'sensitive_pattern_matches': sensitive_count,
            'serialization_sizes': {
                f'ascii={ascii},indent={indent}': len(json.dumps(data, ensure_ascii=ascii, indent=indent).encode()) + 1
                for ascii in (False, True) for indent in (None, 2, 4)},
        })
        documents[commit[:7]] = data
    old = documents['0538918']
    last = documents['6552801']
    current_raw = (ROOT / 'agent/conversation.json').read_bytes()
    current = strict(current_raw)
    current_changes = differences(old, current)
    assert current_changes == ['/version_context/runtime_relation', '/version_context/prior_platform_feedback']
    report = {
        'rules_source': 'participant-supplied 新赛题.md sections 3.4 and 4.4',
        'historical_inputs': records,
        '053_to_655_comparison': {
            'conversation_content_strings_identical': all(a['content'] == b['content'] for a, b in zip(old['conversations'], last['conversations'])),
            'all_13_conversation_records_same': old['conversations'] == last['conversations'],
            'experiment_output_strings_identical_count': sum(a['output'] == b['output'] for a, b in zip(old['experiments'], last['experiments'])),
            'changed_json_pointers': differences(old, last),
        },
        'new_material': {'sha256': hashlib.sha256(current_raw).hexdigest(), 'bytes': len(current_raw),
                         'changed_pointers_from_053': current_changes,
                         'conversation_records_identical': old['conversations'] == current['conversations'],
                         'experiment_records_identical': old['experiments'] == current['experiments'],
                         'same_digest_as_valid_historical_input': False},
        'platform_locked_material_digest_available': False,
        'official_grader_report_available': False,
        'root_cause_confirmed': False,
        'official_grader_executed': False,
    }
    DEST.mkdir(parents=True, exist_ok=True)
    (DEST / 'historical-comparison.json').write_bytes((json.dumps(report, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
    print(json.dumps({'passed': True, 'historical_inputs_checked': len(records),
                      'output': str(DEST / 'historical-comparison.json'), 'new_material': report['new_material']}))


if __name__ == '__main__':
    main()
