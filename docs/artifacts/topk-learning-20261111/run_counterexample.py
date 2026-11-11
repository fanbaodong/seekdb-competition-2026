"""Replay participant's revised sequence against unchanged selection models."""
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import run_tie_case as previous

ROOT = Path(__file__).resolve().parent
h = previous.h


def main():
    before = (ROOT / 'counterexample-before-test.json').read_bytes()
    started = datetime.now(timezone.utc).isoformat()
    assert json.loads(before)['items'][-1]['answer_captured_at_utc'] < started
    vectors = dict(previous.INPUT)
    order = [7, 5, 3, 1, 2, 9]
    inputs = [(key, vectors[key]) for key in order]
    # Reuse the exact previous algorithms. Only their input order changes.
    previous.ROWS = [(math.sqrt(sum(float(previous.f32(x)) ** 2 for x in vector)), key) for key, vector in inputs]
    correct = previous.model('correct_lexicographic_order')
    wrong = previous.model('distance_only_admission')
    differences = [i + 1 for i, (a, b) in enumerate(zip(correct['trace'], wrong['trace'])) if a['ranked_result'] != b['ranked_result']]
    assert differences == [5, 6]
    assert correct['result'] == [[1, 1.0], [2, 2.0], [3, 2.0]]
    assert wrong['result'] == [[1, 1.0], [3, 2.0], [5, 2.0]]
    assert correct['replacements'] == 2 and wrong['replacements'] == 1
    for i, step in enumerate(correct['trace'], 1):
        assert step['ranked_result'] == [[key, distance] for distance, key in sorted(previous.ROWS[:i])[:3]]
    meta = {
        'kind': 'participant_designed_admission_counterexample_execution',
        'started_at_utc': started, 'passed': True,
        'participant_snapshot_sha256': hashlib.sha256(before).hexdigest(),
        'entry_script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'reused_model_script_sha256': hashlib.sha256((ROOT / 'run_tie_case.py').read_bytes()).hexdigest(),
        'authorship': 'Participant supplied changed order, predictions, divergence step and learning reflection; Agent ran unchanged models plus independent full-sort checks and Docker queries.',
        'arrival_order': order, 'first_divergence_step': differences[0],
        'correct_model': correct, 'distance_only_admission_model': wrong,
        'limits': 'This demonstrates the negative-control defect for the proposed arrival order; it is not a defect observed in the production database. Production iteration follows primary-key order, so its internal replacement count is not inferred from this model.',
    }
    model_path = ROOT / 'counterexample-model-result.json'
    assert not model_path.exists()
    model_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    run = h.Run(SimpleNamespace(image=previous.IMAGE, output_root=ROOT / 'docker-runs', timeout=30))
    run.report['participant_snapshot_sha256'] = meta['participant_snapshot_sha256']
    run.report['entry_script_sha256'] = meta['entry_script_sha256']
    run.report['scope'] = 'Actual Docker query output for each revised participant-data prefix. Only result equality, not internal scan/replacement counts, is measured.'
    code = 0
    try:
        run.resolve_image()
        volume = run.volume('participant-counterexample')
        db = run.session('participant-counterexample', volume)
        db.sql('CREATE TABLE points (id BIGINT PRIMARY KEY, v VECTOR(2));')
        case = {'id': 'counterexample-prefixes', 'prefixes': []}
        run.report['scenarios'].append(case)
        query = "SELECT id, L2_DISTANCE(v,'[0,0]') AS distance FROM points ORDER BY distance LIMIT 3;"
        for i, (key, vector) in enumerate(inputs, 1):
            literal = json.dumps(vector, separators=(',', ':'))
            db.sql("INSERT INTO points VALUES (%d,'%s');" % (key, literal))
            oracle = [[key, distance] for distance, key in sorted(previous.ROWS[:i])[:3]]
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
    print(json.dumps({'model_passed': True, 'first_divergence': differences[0],
                      'correct': correct['result'], 'wrong': wrong['result'],
                      'replacements_correct_wrong': [correct['replacements'], wrong['replacements']],
                      'docker_completed': run.report['completed'], 'docker_result': str(run.path / 'result.json'),
                      'error': run.report.get('error')}, ensure_ascii=True))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
