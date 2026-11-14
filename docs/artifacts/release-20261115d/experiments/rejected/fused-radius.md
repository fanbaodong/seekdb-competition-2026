# Standard validation complete: no stable material net gain

All 18 native trials and all 36 Docker write/query phases completed successfully. No sample was removed or retried. Exact outputs and persistence checks passed. This result supersedes the preparatory status in README/ready.json; frozen preparation manifests remain unchanged.

The candidate is the actual fused_radius production image `sha256:7dce9f23a02d6f769ce0067681b47c7cdd5df46d52413016bf843a5ae16e20b1`, runtime `a1b65bf643952bee9d499c1349a284da9a91a17b5a3f5e41e8a2ea71f20941dd`. Baseline is fixed 5ec image `sha256:24c5bddeddbe0b7afe37a3ee62f1e3a6dfee8c95fa398920963a1f270f6c89f5`, runtime `55772f1567b7b875ada08c4237780520cabc2edbbe4fd41ea3db670bd3893919`. Current testing context/AP is locked to SHA `2dc43d4445eb9e5826e609c3a2f9500ccbf1f19f8c9381f99e9dc2e7ffef5c2c`.

Docker limits and original drivers are unchanged: 2 CPUs, 512 MiB, no swap, 10,000 rows, 128 dimensions, 1,000 queries, K=10, batch=100 and 20 warmups. Seeds are 17151-17153; all paths and hashes are in manifest.json and the two execution receipts.

| Distribution | Phase | Baseline T (s) | Candidate T (s) | T medians change | T paired median | B medians, both (bytes) | Baseline M / candidate M (bytes) | M medians change |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| default | write | 0.661799 | 0.635146 | -4.03% | -4.03% | 4788224 | 6279168 / 5877760 | -6.39% |
| default | query | 0.457621 | 0.454635 | -0.65% | -0.65% | 4792320 | 6705152 / 6606848 | -1.47% |
| normal | write | 0.655265 | 0.713740 | +8.92% | +1.50% | 6066176 | 7233536 / 7122944 | -1.53% |
| normal | query | 0.438016 | 0.415353 | -5.17% | -1.38% | 6070272 | 8560640 / 8622080 | +0.72% |
| uniform64 | write | 0.649087 | 0.639764 | -1.44% | -0.44% | 6066176 | 7229440 / 7192576 | -0.51% |
| uniform64 | query | 0.431590 | 0.453968 | +5.18% | +1.79% | 6070272 | 8028160 / 8208384 | +2.24% |

Lower is better for all T/B/M metrics. Ratio of medians and median of same-seed ratios are different summaries; both are retained. B medians match in every distribution/phase, but only 17/18 individual pairs match: the first default baseline write trial has higher B, giving candidate -34.10% in that pair. That observation is retained without attributing it to a storage change.

Native query median changes are default +0.79%, normal -12.11%, uniform64 -0.83%. Native write median changes are default +6.63%, normal +1.09%, uniform64 -10.77%. The normal compute benefit therefore does not translate into a large stable standard-resource gain.

The unmodified matrix driver reports local proxy medians 0.504417 / 0.501558 / 0.496685 for default / normal / uniform64. These are local comparisons with this fixed image, not an official baseline, online E conversion, or forecast. They should not be pooled into an invented official score.

Decision: do not adopt/push this candidate as a substantial overall improvement on the current evidence. The normal query improvement is accompanied by a normal write slowdown; uniform64 queries are slower in every paired Docker trial. M is slightly higher for normal and uniform64 queries, and B has no median improvement. All artifacts remain reusable in full if a later justified decision selects this exact image; no advantageous subset may replace this complete result.

Every individually worse Docker measurement follows. Complete original metric values and all improved/equal samples are in complete-summary.json and matrix-01/{default,normal,uniform64}.json.

| Distribution | Phase | Metric | Seed | Candidate change |
|---|---|---|---:|---:|
| default | write | M_cgroup_peak_bytes | 17153 | +2.56% |
| default | query | T_seconds | 17153 | +10.12% |
| normal | write | T_seconds | 17151 | +1.50% |
| normal | write | T_seconds | 17152 | +8.92% |
| normal | query | T_seconds | 17153 | +4.27% |
| normal | query | M_cgroup_peak_bytes | 17151 | +0.72% |
| normal | query | M_cgroup_peak_bytes | 17153 | +6.96% |
| uniform64 | write | T_seconds | 17153 | +2.26% |
| uniform64 | write | M_cgroup_peak_bytes | 17151 | +1.08% |
| uniform64 | query | T_seconds | 17151 | +7.62% |
| uniform64 | query | T_seconds | 17152 | +1.79% |
| uniform64 | query | T_seconds | 17153 | +0.55% |
| uniform64 | query | M_cgroup_peak_bytes | 17151 | +4.79% |
| uniform64 | query | M_cgroup_peak_bytes | 17153 | +2.24% |

The canonical repository was not edited, committed or pushed. The quiet timing window has ended and CPU was returned to root.
