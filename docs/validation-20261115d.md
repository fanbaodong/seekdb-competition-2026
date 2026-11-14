# Local validation — 2026-11-15, successor to 5ec7106

The user-confirmed formal baseline is **5ec7106834a39fc6747c23360df91a8f715cd1e3**, MySQL passed, **E = 4791.770342**, AP = 1.5. All new measurements below are local. They do not establish a formal 5500 result or a conversion from the local 0–1 proxy to displayed platform points.

These engineering changes and tests were performed independently by the Agent. They are not student-learning evidence. Only same-run paired measurements establish the comparisons below; pre-interruption results, later resumed runs and distinct experimental workloads are not pooled or added together. Interrupted or failed exploratory evidence remains separate.

After each response, an eligible pipe/socket reader observes readiness for at most 512 microseconds or 8192 nonblocking poll calls, then uses the original std::getline. The policy requires at least two CPUs in the process affinity and sufficient quota in every readable visible cgroup-v2 level. Unknown or restricted resources, buffered input, EOF and errors retain the original reader. Ready output, response flushing, SQL execution, exact TopK, transaction synchronization and storage are unchanged. The committed unit test checks quota parsing, buffer/EOF behavior, time and iteration limits, descriptor flags and readiness events.

The confirmed improvement applies to the enabled local two-CPU Docker route: nine of nine fresh query pairs improved, with query medians lower by 11.75%, 13.16% and 11.62%. The exploratory matrix also contains a poll512 default-seed19152 query that was 9.67% slower; it remains in the evidence. Polling consumes more CPU: exploratory cumulative query-container CPU medians were approximately 629-658 ms versus 193 ms for baseline, including preparation and warmup; these are not isolated query CPU times. No throttling was observed in the 72 exploratory phases. Native polling was disabled by the conservative resource gate, and native query medians changed by -0.32%, +2.56% and +8.61%; this is not a universal no-regression result. The official performance resource configuration, reference costs and mapping of the documented normalized formula to displayed points remain insufficient to predict or guarantee 5500+. No formal evaluation is started by this release.

Selected candidate: **512 microsecond bounded stdin readiness polling**. Tested image `sha256:988bfaa56ddea8d56cd02f70d2ae95033b75b2e4b4c05d62b8679db578b0902a`; runtime SHA-256 `4fc356c883e21ff98678c25d1237f55628af1fdeb0916d735e1a83be391d1f5a`.

## Final Docker resource matrix

Two immutable production images × three distributions × three seeds × write/query = 36 phases. T is end-to-end JSONL/Docker wall time. B is the local all-device physical I/O proxy. M is full cgroup peak, including file cache and preparation. The local cache/device environment is not the organizer environment. All slow samples remain in the raw artifacts.

| Distribution | Phase | Baseline T (s) | Candidate T (s) | T change | Baseline B | Candidate B | Baseline M | Candidate M |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| default | write | 0.693343 | 0.677814 | -2.24% | 4788224 | 4788224 | 5836800 | 5865472 |
| default | query | 0.486366 | 0.429229 | -11.75% | 4792320 | 4792320 | 6709248 | 6713344 |
| normal | write | 0.757488 | 0.738372 | -2.52% | 6066176 | 6066176 | 7061504 | 7143424 |
| normal | query | 0.528893 | 0.459300 | -13.16% | 6070272 | 6070272 | 8667136 | 8695808 |
| uniform64 | write | 0.736242 | 0.709780 | -3.59% | 6066176 | 6066176 | 7155712 | 7118848 |
| uniform64 | query | 0.519028 | 0.458739 | -11.62% | 6070272 | 6070272 | 7970816 | 8019968 |

The proxy uses baseline metric medians, then computes each candidate seed with epsilon (0.001 s, 1 MiB, 1 MiB), weights (0.6, 0.2, 0.2), and `(write + 2 × query)/3`; only then is the three-seed median taken. Independent recomputation exactly matches the original driver.

| Distribution | Three per-seed E proxies | Median |
| --- | --- | ---: |
| default | 20151: 0.513907347, 20152: 0.514301423, 20153: 0.505731826 | 0.513907 |
| normal | 20151: 0.510019715, 20152: 0.516596740, 20153: 0.515475700 | 0.515476 |
| uniform64 | 20151: 0.513778002, 20152: 0.512821841, 20153: 0.514937163 | 0.513778 |

## Production native JSONL comparison

These 18 directly executed trials use Docker-exported production binaries in the recorded rotated order. Independent full-sort answers and bitwise restart checks passed. Native timing does not include Docker transport and supplies no cgroup B/M.

| Distribution | Write baseline → candidate (s) | Change | Query baseline → candidate (s) | Change |
| --- | --- | ---: | --- | ---: |
| default | 0.565981 → 0.532982 | -5.83% | 0.099232 → 0.098917 | -0.32% |
| normal | 0.598786 → 0.594848 | -0.66% | 0.093690 → 0.096091 | +2.56% |
| uniform64 | 0.576129 → 0.593197 | +2.96% | 0.088040 → 0.095619 | +8.61% |

## Correctness and resource gates

All gates use the selected image or the explicitly matched source snapshot: untouched official public 20/20, JSONL, cache visibility, Q7 production oracle, storage compatibility, 35 crash scenarios, CTest and two datasets larger than 128 MiB under a 128 MiB/no-swap limit. Both resource runs recorded zero OOM/OOM-kill events. Exact counts and output remain in final-gates/result.json.

The later committed-archive rebuild and remote-SHA push check are separate release steps; this pre-commit evidence collection does not claim they have run.

## AP material

Only `agent/conversation.json` is the AP entry. Its SHA-256 is `2dc43d4445eb9e5826e609c3a2f9500ccbf1f19f8c9381f99e9dc2e7ffef5c2c`, 128,595 bytes, with 2,477 bytes below the 128 KiB limit. The original 13 records and 5 experiments remain unchanged; one cache-learning chain adds two authentic participant answers. Agent implementation and tests are attributed to the Agent. The full local input/provenance checks passed; no official grader has been run locally and validity/score is not guaranteed. External AP audits and source archives are not added to the submission tree.

## Exploratory and rejected evidence

- Complete independent confirmation and native regressions (limitation): [raw evidence](artifacts/release-20261115d/experiments/polling/confirmation.md).
- All four polling windows and CPU costs (exploratory): [raw evidence](artifacts/release-20261115d/experiments/polling/exploratory-summary.md).
- All 24 default exploratory phases (exploratory): [raw evidence](artifacts/release-20261115d/experiments/polling/exploratory-default.json).
- All 24 normal exploratory phases (exploratory): [raw evidence](artifacts/release-20261115d/experiments/polling/exploratory-normal.json).
- All 24 cast-uniform exploratory phases (exploratory): [raw evidence](artifacts/release-20261115d/experiments/polling/exploratory-uniform64.json).
- Actual binary delayed-input CPU branch diagnostic, not a speed benchmark (exploratory): [raw evidence](artifacts/release-20261115d/experiments/polling/production-gate-diagnostic.json).
- Actual binary and Docker input-boundary correctness (selected_numeric): [raw evidence](artifacts/release-20261115d/experiments/polling/runtime-checks.json).
- Resource policy probe and header checks (selected_numeric): [raw evidence](artifacts/release-20261115d/experiments/polling/policy-check.json).
- Fused query kernel not adopted after full resource comparison (rejected): [raw evidence](artifacts/release-20261115d/experiments/rejected/fused-radius.md).
- Write profile did not justify a parallel INSERT implementation (rejected): [raw evidence](artifacts/release-20261115d/experiments/rejected/parallel-insert.md).
- Bound-stage and wakeup diagnostic did not justify query parallelism (rejected): [raw evidence](artifacts/release-20261115d/experiments/rejected/query-parallelism.txt).
- Projection reuse deferred after actual-binary timing (rejected): [raw evidence](artifacts/release-20261115d/experiments/rejected/projection-reuse.md).

Exploratory/core timings and rejected variants are not substituted for selected-image production measurements. Component speedups from different experiments are not compounded into a claimed total. Instruction-set-specific benefits, when present, depend on the deployment CPU; the fallback remains part of correctness validation.
