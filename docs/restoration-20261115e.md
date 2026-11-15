# Runtime restoration, 2026-11-15

The user reported MySQL pass, E = 3889.006948 and AP = 3.0 for `7054509e4c0ba8d704f36f3097583d6b23a889f1`. The confirmed earlier runtime is `5ec7106834a39fc6747c23360df91a8f715cd1e3`, MySQL pass and E = 4791.770342. The platform supplied no phase-level T/B/M counters, so the exact cause of the performance regression is not established. The bounded polling experiment increased measured CPU cost and its local latency gain did not transfer to the reported formal result; it is rejected.

`CMakeLists.txt` and `tools/stdio_runner.cpp` are restored byte for byte from `5ec7106`; the newly introduced polling header and test are removed. All 36 runtime/build/test input files match the original baseline. The remaining engine, parser, storage format and Dockerfile are unchanged. The new image is `sha256:f96c7b162da1d9d9bec66ea95bf0589419301912afb1933c310095ddb06ff99b`; all nine exported executable hashes match the original image `sha256:24c5bddeddbe0b7afe37a3ee62f1e3a6dfee8c95fa398920963a1f270f6c89f5`. Runtime `minivectordb` SHA-256 is `55772f1567b7b875ada08c4237780520cabc2edbbe4fd41ea3db670bd3893919`.

Fresh checks on that restored image/binary pass: the untouched official public suite (20 cases), core tests, supplemental JSONL regression (623 assertions), and cache visibility regression (56 queries, two sessions). Local raw build and check receipts are retained outside the submission under `MiniVectorDB/perf-20261115e`; the compact receipts below are included for runtime reproducibility. No official evaluation was started.

`agent/conversation.json` remains byte-identical to the AP 3.0 material: 128,595 bytes, SHA-256 `2dc43d4445eb9e5826e609c3a2f9500ccbf1f19f8c9381f99e9dc2e7ffef5c2c`. This release does not claim ten new completed learning chains or attribute new performance experiments to the participant. New questions need genuine participant responses and actual validation before inclusion.

The restored runtime plus the retained AP material has not itself received a formal score. Historical E and AP values from different commits must not be combined into an asserted official result. Future local comparisons use the restored runtime as their baseline; the platform's displayed E scale is not derivable from the published normalized formula without its missing reference measurements and conversion.

- [Binary equality receipt](artifacts/restoration-20261115e/binary-equivalence.json)
- [Fresh checks](artifacts/restoration-20261115e/checks.json)
