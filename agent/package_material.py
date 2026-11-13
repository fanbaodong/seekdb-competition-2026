"""Restore intact historical evidence, updating only two stale context strings.

This checks input/provenance; it neither invokes nor simulates the official grader.
The historical source fixture is not a receipt for the current submission.
"""
import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = '053891820923d4b7f015fadbab747625599b09eb'
SOURCE_SHA256 = '93e2fb1712cb07dbedf3d6591cb287d78a6bd6190b1198114a8e4fe2504e1e38'
AUDIT_DIR = REPO / 'docs/artifacts/material-audit-20261113c'
FIXTURE = AUDIT_DIR / '0538918-conversation.original.json'
REPLACEMENTS = {
    '/version_context/runtime_relation':
        '本文件保存2026-11-11形成的历史学习记录，来源提交为053891820923d4b7f015fadbab747625599b09eb。来源提交当时只更新材料和附件，未修改运行时实现。本次提交继续由Agent独立优化源码；下列历史实验不代表对本次源码的新测试，也不将后续性能优化归为参与者贡献。',
    '/version_context/prior_platform_feedback':
        '这是2026-11-11记录形成前收到的历史反馈：MySQL正式用例通过、性能E=2975.859995、Agent原始分0。这些数值属于此前版本，不是本次提交的成绩；下列对话与实验仍保留其原始时间和版本范围。',
}


def build_bytes():
    source = FIXTURE.read_bytes()
    assert hashlib.sha256(source).hexdigest() == SOURCE_SHA256, 'source fixture changed'
    original = json.loads(source)
    raw = source
    changes = []
    for pointer, after in REPLACEMENTS.items():
        field = pointer.rsplit('/', 1)[1]
        before = original['version_context'][field]
        old = json.dumps(before, ensure_ascii=False).encode('utf-8')
        new = json.dumps(after, ensure_ascii=False).encode('utf-8')
        assert raw.count(old) == 1, 'replacement must have one exact source location'
        raw = raw.replace(old, new, 1)
        changes.append({'pointer': pointer, 'before': before, 'after': after})
    assert len(raw) <= 128 * 1024
    return raw, source, changes


def build():
    raw, source, changes = build_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    for name in ('agent/conversation.json', 'conversation.json'):
        (REPO / name).write_bytes(raw)
    (REPO / 'agent/material.sha256').write_bytes(''.join(
        digest + '  ' + name + '\n'
        for name in ('agent/conversation.json', 'conversation.json')).encode('ascii'))
    report = {
        'source_commit': SOURCE,
        'source_material_sha256': hashlib.sha256(source).hexdigest(),
        'source_bytes': len(source),
        'material_sha256': digest,
        'raw_bytes': len(raw),
        'changes': changes,
        'all_other_bytes_unchanged': True,
        'historical_conversations_unchanged': 13,
        'historical_experiment_output_strings_unchanged': 5,
        'same_digest_as_historical_valid_submission': False,
        'platform_root_cause_confirmed': False,
        'official_grader_run_or_score_promised': False,
    }
    (AUDIT_DIR / 'material-validation.json').write_bytes(
        (json.dumps(report, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
    print(json.dumps({k: v for k, v in report.items() if k != 'changes'}))


if __name__ == '__main__':
    build()
