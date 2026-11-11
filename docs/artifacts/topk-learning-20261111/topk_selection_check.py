"""Agent-implemented check of participant's bounded candidate-selection idea.

Distances are precomputed distinct numbers, so this checks selection only.
It does not benchmark vector distance computation, SQL, I/O or production code.
"""
import hashlib
import heapq
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
N, K, SEED = 100000, 10, 20261111


def select_topk(rows):
    heap = []
    stats = {'records_examined': 0, 'initial_fills': 0, 'threshold_comparisons': 0,
             'replacements': 0, 'rejections': 0, 'max_candidate_count': 0}
    for distance, row_id in rows:
        stats['records_examined'] += 1
        if len(heap) < K:
            heapq.heappush(heap, (-distance, row_id))
            stats['initial_fills'] += 1
        else:
            stats['threshold_comparisons'] += 1
            if distance < -heap[0][0]:
                heapq.heapreplace(heap, (-distance, row_id))
                stats['replacements'] += 1
            else:
                stats['rejections'] += 1
        stats['max_candidate_count'] = max(stats['max_candidate_count'], len(heap))
    stats['candidate_admissions_including_initial_fill'] = stats['initial_fills'] + stats['replacements']
    result = sorted((-negative_distance, row_id) for negative_distance, row_id in heap)
    assert stats['initial_fills'] + stats['threshold_comparisons'] == len(rows)
    assert stats['replacements'] + stats['rejections'] == stats['threshold_comparisons']
    return result, stats


def main():
    before = (ROOT / 'first-answer-before-test.json').read_bytes()
    answer_record = json.loads(before)
    assert answer_record['items'][0]['participant_answer']
    started = datetime.now(timezone.utc).isoformat()
    assert answer_record['items'][0]['answer_captured_at_utc'] < started
    rows = [(float(i), i) for i in range(1, N + 1)]
    shuffled = list(rows)
    random.Random(SEED).shuffle(shuffled)
    cases = []
    for label, inputs in [('nearest_first', rows), ('farthest_first', list(reversed(rows))),
                          ('shuffled_seed_20261111', shuffled)]:
        selected, stats = select_topk(inputs)
        oracle = sorted(inputs, key=lambda row: (row[0], row[1]))[:K]
        match = selected == oracle
        cases.append({'input_order': label, 'rows': len(inputs), 'k': K,
                      **stats, 'selected': selected, 'full_sort_reference': oracle,
                      'exact_order_and_distances_match': match})
        assert match
    report = {
        'kind': 'candidate_selection_model_check_not_database_benchmark',
        'started_at_utc': started,
        'ended_at_utc': datetime.now(timezone.utc).isoformat(),
        'passed': True,
        'participant_answer_sha256': hashlib.sha256(before).hexdigest(),
        'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'python_version': sys.version,
        'author_of_script_and_test_inputs': 'Agent',
        'origin_of_algorithm_idea': 'participant first answer in fresh session',
        'agent_implementation_choice': 'Use a max heap holding at most K candidates, implemented with negated numeric distances. The participant described slots and a threshold; this specific data structure choice is Agent-authored.',
        'input_definition': 'The same 100000 (distance,id) pairs: distance=float(i), id=i for i=1..100000. Only input order differs. No equal distances in this experiment.',
        'counter_definition': 'replacements excludes the first 10 fills. threshold_comparisons counts only comparisons with the current worst distance, not internal heap comparisons or distance computation.',
        'limits': 'A selection-layer experiment with precomputed distances, not a run of the database engine. All distances are examined. It does not measure or reduce vector-distance work, official time, I/O or database memory. The test harness retains input and reference arrays; max_candidate_count describes only the selection heap.',
        'cases': cases,
    }
    raw = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')
    output = ROOT / 'topk-selection-result.json'
    assert not output.exists(), 'Retain the first output; do not overwrite without a new run identifier.'
    output.write_bytes(raw)
    print(json.dumps({'passed': True, 'cases': [{'order': x['input_order'], 'fills': x['initial_fills'],
                                               'replacements': x['replacements'], 'rejections': x['rejections'],
                                               'match': x['exact_order_and_distances_match']} for x in cases]}))


if __name__ == '__main__':
    main()
