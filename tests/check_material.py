"""Check delivered input and citations, not a hidden grader or its output.

No external artifact or Git history is required by this format check. Historical
authorship provenance is audited separately, rather than reconstructed here.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def resolve(document, pointer):
    assert isinstance(pointer, str) and pointer.startswith('/')
    value = document
    for part in pointer.split('/')[1:]:
        assert not re.search(r'~(?![01])', part), 'invalid JSON pointer escape'
        part = part.replace('~1', '/').replace('~0', '~')
        if isinstance(value, list):
            assert re.fullmatch(r'0|[1-9][0-9]*', part), 'invalid array index'
            value = value[int(part)]
        else:
            value = value[part]
    return value


def main():
    spec = importlib.util.spec_from_file_location('material_packager', ROOT / 'agent/package_material.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    raw = module.build_bytes()
    data = json.loads(raw)
    assert raw == (ROOT / 'conversation.json').read_bytes(), 'material copies differ'
    digest = hashlib.sha256(raw).hexdigest()
    expected = ''.join(digest + '  ' + path + '\n' for path in module.PATHS).encode('ascii')
    assert (ROOT / 'agent/material.sha256').read_bytes() == expected, 'digest declaration differs'
    count = 0
    def citations(value):
        nonlocal count
        if isinstance(value, dict):
            if 'pointer' in value and ('quote' in value or 'exact_excerpt' in value):
                quote = value.get('quote', value.get('exact_excerpt'))
                target = resolve(data, value['pointer'])
                assert isinstance(target, str), 'citation target must be a string'
                assert isinstance(quote, str) and 0 < len(quote) <= 240
                assert quote in target, 'citation is not an exact excerpt'
                count += 1
            for child in value.values():
                citations(child)
        elif isinstance(value, list):
            for child in value:
                citations(child)
    citations(data.get('evidence_locations', []))
    patterns = [rb'github_pat_', rb'gh[pousr]_[A-Za-z0-9]{20,}',
                rb'AKIA[A-Z0-9]{16}', rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
                rb'https?://[^\s/\"<>]+:[^\s/\"<>]+@']
    assert not any(re.search(pattern, raw) for pattern in patterns), 'possible credential; do not print it'
    print(json.dumps({'passed': True, 'bytes': len(raw), 'sha256': digest,
                      'locally_supplied_citations_checked': count,
                      'official_grader_run': False,
                      'platform_material_lock_verified': False}))


if __name__ == '__main__':
    main()
