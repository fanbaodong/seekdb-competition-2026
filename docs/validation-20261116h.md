# Selected candidate validation: Q7 mask batching and input-buffer hysteresis

**Precommit validation record.** `q7_mask_hysteresis` is the reviewed choice after the final four micro-candidates were rejected. All selected-image correctness and resource gates passed, including the official 20 public cases. Commit archive rebuild, all nine executable identities and complete Docker Config equality must still be verified by the publication tool after creating the commit. No online score or 5200 attainment is claimed.

The confirmed parent is `c51a647754edcae83984aa6df965867ede0993ba` (user-reported online E=4936.728362, AP=14.5). The candidate batches Q7 survivors with a fixed conservative bound and releases a large input string after three consecutive sufficiently short requests. Exact final distance/primary-key ordering and storage format are preserved by design; correctness claims below are limited to completed tests.

## Measurement scopes

Tables show ratios of three-run medians, with negative percentages meaning lower time or memory. Paired ratios are kept separately in the accompanying JSON. Baseline and candidates use the same workload within each study; seeds differ between studies.

- Standard Docker: 10,000 rows, 128 dimensions, 1,000 queries, K=10, half filtered, 20 warmups; 2 CPU/512 MiB, pinned database CPUs 2,4 and client CPU 6. T is interactive wall time; M includes the full cgroup peak and page cache. B is local all-device I/O. Seeds 99161–99163.
- Long Docker diagnostic: same source 1,000 queries and truths replayed 10 times, 10,000 executions, 20 warmups; writes unchanged. It changes the workload and is not the official/spec 1,000-query result. Seeds 101161–101163.
- Native interactive: exact exported production binaries, 1,000 queries, database CPU 2/client CPU 6, no Docker memory quota or cgroup B/M. The reused driver makes a first-query diagnostic and a post-warmup diagnostic in addition to 20 warmups, so 22 requests precede timing. Seeds 102161–102163.
- Native CPU replay: pure-mask production binary only in this comparison; 12,000 file-fed requests, process CPU includes one startup/recovery/index preparation. It is neither interactive wall T nor a combo CPU measurement. Seeds 100161–100163.

## Standard Docker results: negative and positive outcomes retained

| Distribution | Candidate | Write T change | Query T baseline → candidate (s) | Query T change | Query M change | Local proxy E |
|---|---|---:|---:|---:|---:|---:|
| default | q7_mask | -0.08% | 0.547838 → 0.629936 | +14.99% | -3.04% | 0.488376 |
| default | q7_mask_hysteresis | +3.65% | 0.547838 → 0.566391 | +3.39% | -3.93% | 0.496216 |
| normal | q7_mask | -0.13% | 0.614791 → 0.588730 | -4.24% | -0.27% | 0.504661 |
| normal | q7_mask_hysteresis | +2.07% | 0.614791 → 0.617287 | +0.41% | -0.90% | 0.498273 |
| uniform64 | q7_mask | +0.69% | 0.591885 → 0.593384 | +0.25% | -0.06% | 0.499870 |
| uniform64 | q7_mask_hysteresis | -2.56% | 0.591885 → 0.585686 | -1.05% | -1.47% | 0.502497 |

The combo did **not** establish a consistent Docker wall-time gain: default and normal query medians rose, while uniform64 fell slightly. Query M medians fell about 0.9–3.9%; some paired memory samples rose. Local B medians matched within each distribution, but raw cold-read outliers remain in the original reports. Local proxy E is not an official score and does not turn these mixed outcomes into a confirmed improvement.

## Longer Docker run did not resolve the uncertainty

| Distribution | Candidate | Query T baseline → candidate (s) | Ratio of medians | Median paired change | Query M change |
|---|---|---:|---:|---:|---:|
| default | q7_mask | 5.499672 → 5.722299 | +4.05% | +0.60% | +0.06% |
| default | q7_mask_hysteresis | 5.499672 → 5.638045 | +2.52% | +0.71% | -2.72% |
| normal | q7_mask | 5.826458 → 6.094121 | +4.59% | -2.40% | +2.94% |
| normal | q7_mask_hysteresis | 5.826458 → 5.945601 | +2.04% | -6.35% | -1.12% |

Both combo query medians rose, but paired direction was mixed. In normal, the combo pair changes were +8.59%, −8.29%, −6.35%; its median paired change is −6.35% while its ratio of medians is +2.04%. Those are different statistics. Repeating the requests has not demonstrated a stable Docker T benefit.

## Native interactive diagnostic

| Distribution | Candidate | Write T change | Query T baseline → candidate (s) | Query T change |
|---|---|---:|---:|---:|
| default | q7_mask | -0.13% | 0.124511 → 0.108781 | -12.63% |
| default | q7_mask_hysteresis | -1.74% | 0.124511 → 0.110299 | -11.41% |
| normal | q7_mask | +6.35% | 0.129014 → 0.127198 | -1.41% |
| normal | q7_mask_hysteresis | +0.69% | 0.129014 → 0.121182 | -6.07% |
| uniform64 | q7_mask | +7.26% | 0.138465 → 0.143573 | +3.69% |
| uniform64 | q7_mask_hysteresis | -1.82% | 0.138465 → 0.119456 | -13.73% |

Combo query medians improved 6.1–13.7%, and 8 of 9 paired samples were faster. The default pairs were +1.07%, −11.41%, −18.50%; all normal and uniform64 pairs were faster. This is useful diagnostic evidence, not an official T/B/M result. Pure mask alone had mixed native interactive results, including a slower uniform64 median.

## Earlier production-binary CPU diagnostic: pure mask only

| Distribution | CPU baseline → pure mask (s) | Ratio of medians | Median paired change |
|---|---:|---:|---:|
| default | 0.573150 → 0.580637 | +1.31% | -0.89% |
| normal | 0.799064 → 0.711594 | -10.95% | -10.21% |
| uniform64 | 0.705998 → 0.689706 | -2.31% | -1.17% |

The normal CPU reduction is about 11%, but this run did not measure combo CPU. It must not be copied onto combo or interpreted as an equal improvement in Docker wall time. Earlier host-compiled CPU trials used different binary identities and are not substituted here.

The observation that native/file-fed runs and Docker interactive runs differ is consistent with transport or scheduling costs, but it does not isolate their causes. Seeds, limits, warmup and execution paths differ. There is no measured fixed-overhead decomposition, and no basis to subtract these totals and label the difference entirely as Docker attach overhead.

## Final CPU replay: combo measured directly

A later independent three-seed replay (104161–104163) directly measured the same selected production binary. It retains the CPU-replay scope: 12,000 file-fed executions, startup/recovery/preparation once, no official wall T or cgroup B/M claim.

| Distribution | CPU baseline → combo (s) | Ratio of medians | Median paired change |
|---|---:|---:|---:|
| default | 0.576078 → 0.570465 | -0.97% | +0.01% |
| normal | 0.766487 → 0.722768 | -5.70% | -5.70% |
| uniform64 | 0.650383 → 0.641758 | -1.33% | -2.61% |

Default pairs changed −13.34%, +0.01%, +1.64%; its −0.97% ratio of medians is not an every-seed improvement. All three normal pairs and all three uniform64 pairs improved. These direct results replace any need to infer combo CPU from pure mask, but they do not erase the negative Docker measurements.

The last four micro-candidates were rejected. The table compares each candidate with pure mask in its own completed replay; it does not combine different run baselines.

| Rejected candidate | default CPU change | normal CPU change | uniform64 CPU change |
|---|---:|---:|---:|
| q7_mask_scale | +1.69% | -2.23% | -4.37% |
| q7_mask_ref_value | +1.73% | +0.10% | -2.39% |
| q7_mask_contiguous | +1.79% | -3.71% | +2.57% |
| q7_mask_gather32 | -0.44% | +10.20% | -1.13% |

Scale, Ref-by-value and contiguous-four-row changes used seeds 103161–103163 and all worsened default medians. The gather32 decode branch used seeds 104161–104163 and worsened normal by 10.20% versus pure mask. Correct mathematical decoding alone was insufficient to justify adoption. No rejected micro-change is included in the selected combo.

## Memory-only evidence and rejected directions

The earlier standalone hysteresis matrix reduced query M in all nine paired samples; query M median changes were −4.35%, −2.85%, −5.98%. Combo reductions are smaller in the current matrix and are reported above without inheriting the standalone magnitude. Both Q4 clipping alternatives were rejected: all three risk-case query medians became slower, and there was no robust composite gain. The one-outlier baseline self-E was affected by cold reads, so it is inaccurate to describe all candidate proxy medians as below every measured baseline self-E.

## Correctness and remaining gates

Completed standard/long matrices and native runs checked every output against the independent exact oracle and verified stored float32 data after restart. Both production mask candidates passed the separate 467-query boundary test; identity is traced through the frozen build export and launcher provenance, because the boundary report itself lacks a binary SHA.

The separate full-program ASan/UBSan build, boundary and outlier checks passed on the pure-mask host binary. This is not a sanitizer claim for the combo production image. The previous 389-query host runtime check must not be relabeled as the final production gate.

The selected combo production binary has now passed `input_buffer_protocol.py`: two long inserts, three short requests, rollback exclusion, regrowth to another long input, and restart all matched the expected 1,024 committed rows. Its binary SHA matches the selected build. This is a correctness check, not a measured memory or speed benefit.

The selected-image final gates passed: official public 20 cases; 623 protocol checks; 56 cache cross-checks; 389 production Q7 oracle queries; 18,980 storage assertions; 11 grouped-storage cases; 35 original-format plus 35 fractional-format crash scenarios; and all 12 CTest tests. The separately completed production batch-boundary suite checked another 467 queries. With a 128 MiB container limit, both 184,892,640-byte and 205,372,640-byte datasets completed without OOM; this is functional resource validation, not a scored peak-memory measurement. The source-derived mixed-format resource binary was checked against the selected image by the gate helper. The exact gate report identity is retained in the JSON. After commit creation, the release script requires an archive rebuild, all nine executable hashes and complete Docker Config equality before push; that post-commit receipt is external to this precommit record.

## AP material

The selected single `agent/conversation.json` is 130828 bytes (limit 131072, headroom 244) with SHA-256 `9d916b9b898a793235ce5b284c331707d2a388dfbb46acb6911ece2fec060d30`. Strict JSON, duplicate-key/nonfinite checks and credential-pattern scan passed. The old 53 conversations match c51; 7 new user answers match saved actual replies verbatim across 3 new learning chains, including their mistakes. Agent questions are labeled excerpts, Agent corrections remain Agent text, and model outputs are distinguished from measurements. This audit is not an official AP score or a guarantee against review disagreement.

## Release decision and score target

The performance choice is reviewed: select `q7_mask_hysteresis` and reject the final four micro-candidates. Native interactive and direct combo CPU diagnostics support workload-dependent benefits, while standard Docker and long Docker measurements do not establish stable wall-time gains. This is a measured tradeoff, not proof that the next official score will rise. Final correctness gates and archive identity remain mandatory before publication.

5200 is a target, not a result or promise. Its displayed-score ratio to 4936.728362 is about +5.33%, but the mapping from the published normalized formula to platform numbers and the organizer baseline metrics are unavailable. No speedup percentage here proves 5200 or 5500. No online evaluation has been invoked by this preparation.

## Evidence identity

Selected combo image: `sha256:a5566f93635d4c49f0e3d29464443ae1fb442225c195d14a46e3b9aba2a1452f`; `minivectordb` SHA-256: `833e969316db15b81e35ea694671ea3311cc8ca3f57bc2c2088a0f3b84e07b1f`. Compact raw pair statistics, scope details and source report hashes are in `validation-20261116h.json`. Original detailed logs remain external and are not substituted for the single AP material file.
