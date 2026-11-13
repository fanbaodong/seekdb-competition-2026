# Second revision — 2026-11-13

The participant reports formal gate PASS and E=3097.601629 for 0ae4a16, down
from c493614's reported E=3817.384752, with another invalid Agent result. No
per-phase resource measurements, hardware profile, grader report or locked
material receipt is available. This does not establish which resource caused
the drop or imply participant misconduct. The supplied specification's bounded
E formula also cannot be directly equated to the displayed thousands-scale value
without an explanation of that platform scale.

## Changes and identity

The byte index and pointer candidate cache from 0ae4a16 are removed. Development
returns to c493's exact scan, contiguous offset cache and storage format, adding:

- SSE2 conservative rejection on CPUs without AVX2, retaining the same error
  bound, double admission and primary-key ties. AVX2 still uses its existing path.
- Allocation of filtered candidate lists by their actual count, without a
  full-table temporary plus shrink copy.
- Direct parsing of ordinary quoted query vectors; unusual syntax and numeric
  boundaries fall back to the original parser. No result cache is introduced.
- Const-reference vector normalization and bounded initial vector capacity.
- No row remap for a commit-only marker. All writes still complete `fdatasync`
  before acknowledgement; statement visibility, truncation and recovery map the
  required row bytes. No `mremap`, relaxed durability or LTO is used.

Performance choices and tests are independent Agent work, not participant
learning evidence. [Design](design.md) and [numeric bound](numeric-screen.md)
describe the active implementation.

Candidate image: `sha256:a3a4bbec2f604f4bca92498ade4becef8ed30cd325b884aa9f22465c28285485`.
Executable SHA-256: `dbaf675b88f06e0043e2b6a529c72ad9512c7abdf5fbc82e3bb5af6a3bd7e456`.
Baseline image: `sha256:67f2c2ef38b0e17f888051fa26bfa62a60ca99b512b8ab963cf81c799decefc0`.
These are local identities, not platform receipts. The
[manifest](artifacts/release-20261113b/release-context.json) binds every tested
build input. All 49 official files remain unchanged from official f4d4e266.

## Final checks

All 20 unmodified official public cases pass on the default Docker entry point.
Core tests pass 19,480 assertions, parser smoke/boundaries and 10,000 fuzz inputs
pass, query regression passes 2,439,018 assertions, and JSONL regression passes
623 assertions. All 35 crash cases pass, including unread commits recovering
only 0 or 64 rows, acknowledged commit durability, failed/uncommitted statements,
sentinels and independent file decoding. The 246,272,640-byte / 4096-dimensional
dataset passes under 128 MiB without swap or OOM. These are public/supplemental
checks, not a claim of hidden-case passage or power-loss fault coverage.

A separate temporary build forces both AVX2 dispatch choices false. It passes
2,367,018 query assertions and three independent full-sort/restart benchmarks.
The parser comparison against immutable c493 passes 220,034 quoted/unquoted
cases with matching acceptance/error codes and float32 bits. These builds are
labeled separately; they do not change production dispatch or identify the
official CPU. Receipts are in [the artifact directory](artifacts/release-20261113b/).

## Performance evidence

Five alternating pairs use new seeds 7171–7175, 2 CPUs, 512 MiB, no swap/network,
fresh volumes, 10,000 rows at 128 dimensions, batches of 100 and 1,000 TopK
queries with half filtered. The observer and NumPy full-sort oracle are outside
the database cgroup. All exact results and all persisted rows/float32 bits pass.

| Median measurement | c493 baseline | Candidate |
|---|---:|---:|
| JSONL write seconds | 0.788847 | 0.783163 |
| JSONL query seconds | 0.581568 | 0.581894 |
| Write cgroup peak bytes | 8,040,448 | 7,983,104 |
| Query cgroup peak bytes | 8,097,792 | 8,101,888 |
| Device write bytes, write phase | 6,025,216 | 6,025,216 |
| Device write bytes, query phase | 6,029,312 | 6,029,312 |
| Separate core write seconds | 0.655132 | 0.601252 |
| Separate core query seconds | 0.089821 | 0.087502 |
| Forced-SSE2 core query seconds, 3 pairs | 0.306250 | 0.106094 |

Normal AVX2 transport performance and memory are effectively flat. The query
outlier at seed 7173 and the slower candidate write at seed 7175 are retained
in the raw data; no rounds are discarded. Core write/query reductions are about
8.2%/2.6%, but cannot be substituted for transport improvements. The substantial
2.887x benefit is specific to the forced-SSE2 core path.

The first baseline trial also recorded 1,400,832 read bytes; remaining baseline
and candidate samples recorded zero reads. This cache/accounting effect is not
claimed as an I/O improvement. Device counters are local diagnostics, not the
official dedicated-device B. The removed byte index no longer introduces its
~0.92 MB query peak increase seen in the prior release.

This is a portability and resource-risk improvement over the previous candidate,
not proof of a general AVX2 speed jump. No official E is calculated, and an E
above 4000 has not been demonstrated. See the [full summary and raw receipts](artifacts/release-20261113b/summary.json).

## Material and submission

The [material audit](agent-audit-20261113-second.md) found no identified fabricated
participant answer in the previously submitted file, but did find an incomplete
received answer and weakened record labels. The replacement selects one complete
historical TopK chain, preserving four actual answers, their questions, mistakes,
corrections, five experiments and explicit source labels. It is 32,497 bytes;
strict Python and independent Node checks pass. It neither invents new learning
nor claims these old experiments ran on the new engine.

Source, Dockerfile and material are included in one commit. No formal platform
attempt was initiated by the Agent. The unknown grader's report and locked
digest cannot be certified locally; validity and the official score remain
subject to platform evaluation.

Reproduce the production checks with the commands in README and tag
`minivectordb:release-20261113b`; use fresh output paths. The benchmark command is
`python3 tests/benchmark_protocol.py --docker --baseline <baseline-image> --candidate minivectordb:release-20261113b --seeds 7171,7172,7173,7174,7175 --output /tmp/new-result.json`.
