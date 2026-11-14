# Validation record — 2026-11-15

Selected engineering candidate: **noscalar**. All performance comparisons below are local validation evidence, not new official scores. The user-confirmed formal result for commit **88687c5** is **E = 4203.681454**. Commit **68b42eae33371ccc75a149d3c1df6598542688f7** has **not been submitted for formal evaluation**. This document does not claim that 4500 has been reached or can be guaranteed.

These engineering experiments were carried out independently by the Agent. They are not student-learning or dialogue evidence. The single AP material file is unchanged; none of these experiments is added to AP evidence.

| Identity | Value |
| --- | --- |
| Variant | noscalar |
| Image | `sha256:8ff7b9736986ad58934ad4e3e73acf0f26c594c1e3d65d723831a6e00c772c57` |
| Production runtime SHA-256 | `55772f1567b7b875ada08c4237780520cabc2edbbe4fd41ea3db670bd3893919` |
| AP SHA-256 | `6dc2f7402bcb752ba7dc12a33d634c13fa69cf7cb364fd75bee8dfca17a742dc` |
| Runtime/source manifest | [selected-source.json](artifacts/release-20261115/selected-source.json) |

The selected runtime adds a bounded Q7 rejection fallback when the existing Q4 screen is ineffective, shares a conservative bound across four rows, and prefetches admitted packed-vector rows. Final double distances, primary-key ties, persistent encoding and commit synchronization retain their original behavior. See [the numerical and visibility design](q7-screen.md).

## Final same-run Docker matrix

The complete selection matrix contains **72 phases**: four immutable images × three distributions × three seeds × write/query. Each metric below is the median of its three actual samples. T includes the JSONL/Docker client path; B is local all-device I/O accounting; M is the measured cgroup peak, including file cache. Local devices and cache policy differ from the organizer environment. All raw phases and audited lifecycle evidence remain in [selection artifacts](artifacts/release-20261115/selection/result.json).

| Distribution | Variant | Phase | T (s) | B (bytes) | M (bytes) |
| --- | --- | --- | --- | --- | --- |
| default | 886 | write | 0.799024 | 4788224 | 6656000 |
| default | 886 | query | 0.637547 | 4792320 | 6922240 |
| default | current68 | write | 0.734095 | 4788224 | 5894144 |
| default | current68 | query | 0.610960 | 4792320 | 6701056 |
| default | combo | write | 0.727690 | 4788224 | 6074368 |
| default | combo | query | 0.574619 | 4792320 | 6647808 |
| default | noscalar | write | 0.727370 | 4788224 | 5996544 |
| default | noscalar | query | 0.574520 | 4792320 | 6553600 |
| normal | 886 | write | 0.812585 | 6066176 | 7979008 |
| normal | 886 | query | 0.656367 | 6070272 | 8146944 |
| normal | current68 | write | 0.755619 | 6066176 | 7184384 |
| normal | current68 | query | 0.658760 | 6070272 | 7991296 |
| normal | combo | write | 0.736652 | 6066176 | 7135232 |
| normal | combo | query | 0.587324 | 6070272 | 8675328 |
| normal | noscalar | write | 0.745803 | 6066176 | 7155712 |
| normal | noscalar | query | 0.571949 | 6070272 | 8638464 |
| uniform64 | 886 | write | 0.820150 | 6066176 | 7921664 |
| uniform64 | 886 | query | 0.661885 | 6070272 | 8298496 |
| uniform64 | current68 | write | 0.736646 | 6066176 | 7397376 |
| uniform64 | current68 | query | 0.610750 | 6070272 | 8032256 |
| uniform64 | combo | write | 0.755987 | 6066176 | 7061504 |
| uniform64 | combo | query | 0.596661 | 6070272 | 8003584 |
| uniform64 | noscalar | write | 0.782409 | 6066176 | 7139328 |
| uniform64 | noscalar | query | 0.579043 | 6070272 | 7852032 |

The selected version has a measured tradeoff: uniform64 Docker write T changes 0.736646 → 0.782409 s (+6.21%), while query T changes 0.610750 → 0.579043 s (-5.19%). The other Docker write changes are default -0.92%, normal -1.30%. The uniform64 local proxy vs68 is 0.503494, incorporating the separately measured B/M values above. This does not justify saying writes never regressed. In the independent native ablation, uniform64 write changes +0.74%; native and Docker measurements differ in transport, seeds and observed variation, so neither magnitude is a guarantee.

The local proxy uses the measured reference medians separately for write/query and T/B/M. For each candidate seed: `S = Σ weight × (baseline + ε)/(baseline + candidate + 2ε)`, with weights `(0.6, 0.2, 0.2)` and ε `(0.001 s, 1 MiB, 1 MiB)`; `E_seed = (S_write + 2 S_query)/3`. Only then is the median of the three E_seed values taken. This is not E computed from candidate metric medians, and it is not an online-score conversion. Neither the official frozen baseline nor a conversion from this 0–1 proxy to displayed points is available.

| Distribution | Reference | Per-seed local E | Median local E |
| --- | --- | --- | --- |
| default | vs_68 | 11941: 0.516130236, 11942: 0.507170411, 11943: 0.505808102 | 0.507170 |
| default | vs_886 | 11941: 0.527250879, 11942: 0.518313090, 11943: 0.516956398 | 0.518313 |
| normal | vs_68 | 11941: 0.514037645, 11942: 0.511267878, 11943: 0.510017617 | 0.511268 |
| normal | vs_886 | 11941: 0.519406318, 11942: 0.516632405, 11943: 0.515387632 | 0.516632 |
| uniform64 | vs_68 | 11941: 0.503622263, 11942: 0.503493691, 11943: 0.490975397 | 0.503494 |
| uniform64 | vs_886 | 11941: 0.518958684, 11942: 0.518827130, 11943: 0.506247629 | 0.518827 |

## Actual production-binary native ablation

The separate native run contains **36 rounds**, using actual Docker-exported binaries: four variants × three distributions × seeds 11931, 11932, 11933. Version order rotates, with independent full-sort and float32-bitwise restart checks. Native JSONL measures neither Docker transport nor cgroup B/M. It cannot replace the Docker matrix. All variants and slow samples are retained in [native-ablation/result.json](artifacts/release-20261115/native-ablation/result.json).

| Distribution | Variant | Write (s) | Write Δ vs68 | Query (s) | Query Δ vs68 | Query range (s) | Faster paired queries |
| --- | --- | --- | --- | --- | --- | --- | --- |
| default | current68 | 0.607492 | +0.00% | 0.111522 | +0.00% | 0.110157–0.115046 | 0/3 |
| default | combo | 0.637270 | +4.90% | 0.104037 | -6.71% | 0.103579–0.111119 | 3/3 |
| default | noscalar | 0.622774 | +2.52% | 0.103268 | -7.40% | 0.101907–0.104328 | 3/3 |
| default | q7only | 0.623219 | +2.59% | 0.109860 | -1.49% | 0.106743–0.115120 | 2/3 |
| normal | current68 | 0.643402 | +0.00% | 0.140967 | +0.00% | 0.139789–0.157517 | 0/3 |
| normal | combo | 0.658002 | +2.27% | 0.110342 | -21.72% | 0.105073–0.124784 | 3/3 |
| normal | noscalar | 0.599428 | -6.83% | 0.118340 | -16.05% | 0.114412–0.120436 | 3/3 |
| normal | q7only | 0.610481 | -5.12% | 0.110614 | -21.53% | 0.110440–0.124470 | 3/3 |
| uniform64 | current68 | 0.576741 | +0.00% | 0.104046 | +0.00% | 0.101903–0.104397 | 0/3 |
| uniform64 | combo | 0.606260 | +5.12% | 0.100125 | -3.77% | 0.099228–0.128473 | 2/3 |
| uniform64 | noscalar | 0.581031 | +0.74% | 0.102603 | -1.39% | 0.102564–0.103829 | 2/3 |
| uniform64 | q7only | 0.594457 | +3.07% | 0.105682 | +1.57% | 0.099033–0.106678 | 1/3 |

## Earlier contrary measurements remain separate

The earlier complete 54-phase Docker run measured default combo query 0.546701 → 0.530552 s (-2.95% vs68). The separate earlier default native run measured 0.112124 → 0.117972 s (+5.22%), i.e. about **+5.22% slower**, with overlapping ranges. This disagreement triggered production ablation; it was not discarded, relabeled as another variant, or replaced by selected fast samples. See [earlier matrix](artifacts/release-20261115/earlier-matrix54/result.json) and [earlier native](artifacts/release-20261115/earlier-native9/result.json). The later complete selection/ablation runs use different seeds and remain separate evidence. It is incorrect to say every test was faster.

| Earlier54 distribution | 68 query (s) | Old combo query (s) | Old combo Δ |
| --- | --- | --- | --- |
| default | 0.546701 | 0.530552 | -2.95% |
| normal | 0.579034 | 0.527516 | -8.90% |
| uniform64 | 0.534347 | 0.521745 | -2.36% |

A separate normal-distribution **core-only** experiment measured Q7 block4 -40.47% and the then-combo -41.03% query time vs its core baseline (roughly 39–41% lower in this mechanism study). It supports the Q7 screening mechanism; it is not production JSONL, Docker T/B/M or an online score. Its compiled benchmark is separate from the selected production runtime. There is no exact selected-noscalar core-combination measurement in that experiment; its combo result is not a noscalar result. The complete mechanism data remains in [mechanism-core-combo.json](artifacts/release-20261115/mechanism-core-combo.json).

The selected noscalar candidate excludes the scalar power-of-two decoding change. Any earlier scalar/power2 cold-build gain is excluded from its benefit claims. Only the selected-image measurements above establish its performance; removing that change is not credited with the other candidate’s cold-start figures.

## Frozen-image release gates

All entries below belong to the selected image and runtime SHA shown above. CTest is additional matching-source validation; public/stdio/cache/storage/crash/Q7 tests use the exported production runtime or the official image driver. The 128 MiB helper separately requires rebuilt-runtime identity with the selected image before accepting resource results.

| Gate | Result | Evidence |
| --- | --- | --- |
| Untouched official public suite | 20/20 PASS | [public](artifacts/release-20261115/gates/official-public.json) |
| JSONL stdio | PASS | [gate transcript](artifacts/release-20261115/gates/result.json) |
| Cache/mutation intersections | PASS | [cache](artifacts/release-20261115/gates/cache.json) |
| 001/005 storage compatibility | PASS | [storage](artifacts/release-20261115/gates/storage.json) |
| Independent crash/recovery | 35/35 PASS | [crash](artifacts/release-20261115/gates/crash35.json) |
| Q7 production runtime | 15 suites / 389 oracle queries PASS; no diagnostic counter claim | [Q7](artifacts/release-20261115/gates/q7-production.json) |
| CMake/CTest | PASS, selected matching source | [gate transcript](artifacts/release-20261115/gates/result.json) |
| 128 MiB/no swap | 2 datasets each >128 MiB; no OOM or OOM-kill | [resource](artifacts/release-20261115/gates/resource128.json) |

The source, image, runtime, helper and AP digests are linked in [selected-source.json](artifacts/release-20261115/selected-source.json), [selected-build.json](artifacts/release-20261115/selected-build.json), and [evidence-manifest.json](artifacts/release-20261115/evidence-manifest.json). No performance report is assembled from best samples across runs. No assertion is made that these local results guarantee a higher formal score or 4500 points.
