"""Replay the participant's exact arrival sequence, then check actual Docker SQL.

Negative controls are separate Agent-written model defects, never production edits.
"""
import hashlib
import heapq
import json
import math
import struct
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import run_learning_checks as h

IMAGE = 'sha256:7356cd9f9f9dc6adda55f91e41b234a2848de2a51fe8ff9d83b10bfc60ba98f4'
INPUT = [(7, [2, 0]), (3, [0, -2]), (2, [-2, 0]), (1, [1, 0]), (5, [0, 2]), (9, [9, 0])]
EXPECTED_TOP = [7, 7, 7, 3, 3, 3]
EXPECTED_REPLACEMENTS = [0, 0, 0, 1, 1, 1]


def f32(value):
    return struct.unpack('<f', struct.pack('<f', value))[0]


ROWS = [(math.sqrt(sum(float(f32(x)) ** 2 for x in vector)), key) for key, vector in INPUT]


def model(kind):
    heap, trace, replacements = [], [], 0
    for step, (distance, key) in enumerate(ROWS, 1):
        wrong_tie = kind == 'wrong_heap_tie'
        entry = (-distance, key if wrong_tie else -key)
        decode = lambda node: (-node[0], node[1] if wrong_tie else -node[1])
        action = 'initial_fill'
        if len(heap) < 3:
            heapq.heappush(heap, entry)
        else:
            worst = decode(heap[0])
            admit = distance < worst[0] if kind == 'distance_only_admission' else (distance, key) < worst
            action = 'replace' if admit else 'reject'
            if admit:
                heapq.heapreplace(heap, entry)
                replacements += 1
        trace.append({'step': step, 'input': [key, distance], 'action': action,
                      'heap_top_key': decode(heap[0])[1],
                      'heap_keys_sorted_for_display_only': sorted(decode(node)[1] for node in heap),
                      'replacement_count': replacements,
                      'ranked_result': [[key, dist] for dist, key in sorted(decode(node) for node in heap)]})
    return {'kind': kind, 'trace': trace, 'result': trace[-1]['ranked_result'], 'replacements': replacements}


def main():
    before = (ROOT / 'tie-answer-before-test.json').read_bytes()
    started = datetime.now(timezone.utc).isoformat()
    assert json.loads(before)['items'][-1]['answer_captured_at_utc'] < started
    assert [distance for distance, _ in ROWS] == [2, 2, 2, 1, 2, 9]
    correct = model('correct_lexicographic_order')
    assert [t['heap_top_key'] for t in correct['trace']] == EXPECTED_TOP
    assert [t['replacement_count'] for t in correct['trace']] == EXPECTED_REPLACEMENTS
    for i, item in enumerate(correct['trace'], 1):
        oracle = [[key, dist] for dist, key in sorted(ROWS[:i])[:3]]
        assert item['ranked_result'] == oracle
    controls = [model('wrong_heap_tie'), model('distance_only_admission')]
    for control in controls:
        control['matches_full_sort_on_this_input'] = control['result'] == correct['result']
    model_report = {
        'kind': 'participant_tie_case_model_execution', 'started_at_utc': started,
        'participant_snapshot_sha256': hashlib.sha256(before).hexdigest(),
        'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'design_author': 'Participant: six records, arrival order, replacement rule, heap rule and expected trace. Agent: executable model, full-sort cross-check, negative controls and Docker harness.',
        'passed': True, 'correct_model': correct, 'negative_controls': controls,
        'limits': 'Model replacement counts apply to the specified arrival order. Production scans its primary-key map; Docker responses below verify query results, not internal replacement counts.',
    }
    model_path = ROOT / 'tie-model-result.json'
    assert not model_path.exists()
    model_path.write_text(json.dumps(model_report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    run = h.Run(SimpleNamespace(image=IMAGE, output_root=ROOT / 'docker-runs', timeout=30))
    run.report['participant_snapshot_sha256'] = hashlib.sha256(before).hexdigest()
    run.report['entry_script_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    run.report['scope'] = 'Actual database query outputs for each prefix of participant-provided data. No internal heap replacement counter is measured.'
    code = 0
    try:
        run.resolve_image()
        volume = run.volume('participant-ties')
        db = run.session('participant-ties', volume)
        db.sql('CREATE TABLE points (id BIGINT PRIMARY KEY, v VECTOR(2));')
        case = {'id': 'participant-ties-prefixes', 'prefixes': []}
        run.report['scenarios'].append(case)
        query = "SELECT id, L2_DISTANCE(v,'[0,0]') AS distance FROM points ORDER BY distance LIMIT 3;"
        for i, (key, vector) in enumerate(INPUT, 1):
            literal = json.dumps(vector, separators=(',', ':'))
            db.sql("INSERT INTO points VALUES (%d,'%s');" % (key, literal))
            oracle = [[key, dist] for dist, key in sorted(ROWS[:i])[:3]]
            observation = {'prefix': i, 'full_sort_reference': oracle, 'modes': {}}
            for mode in ('exact', 'ann'):
                response = db.sql(query, mode=mode)
                observation['modes'][mode] = response
                assert response['rows'] == oracle
            case['prefixes'].append(observation)
        db.exit('shutdown')
        run.report['completed'] = True
    except Exception as exc:
        code = 1
        run.report['error'] = repr(exc)
        run.event('experiment_error', error=repr(exc))
    finally:
        run.close()
    print(json.dumps({'model_passed': True, 'heap_tops': EXPECTED_TOP,
                      'replacements': correct['replacements'], 'final_result': correct['result'],
                      'negative_controls': [{'kind': c['kind'], 'result': c['result'], 'matches_reference': c['matches_full_sort_on_this_input']} for c in controls],
                      'docker_completed': run.report['completed'], 'docker_result': str(run.path / 'result.json'),
                      'error': run.report.get('error')}, ensure_ascii=True))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
