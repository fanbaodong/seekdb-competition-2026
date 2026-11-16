# MVDB0007 lossless planar vector storage

New databases use the eight-byte header `MVDB0007`. Existing `MVDB0001`,
`MVDB0005` and `MVDB0006` databases retain their original read/write format;
opening an existing file does not migrate it. A binary that only recognizes an
older header rejects a new v7 file. Keep an older database in its original format
when it must remain readable by that older binary.

## Descriptor and payload

The vector descriptor is still four bytes. Byte 0 selects mode 0–5; byte 1 keeps
the existing exponent meaning. Byte 2 now selects the byte layout in a v7 file.
Byte 3 remains zero. Mode and exponent semantics are documented in
[v5](storage-format.md) and [v6](storage-format-v6.md).

| Layout byte | Accepted modes | 24-bit base layout |
| --- | --- | --- |
| 0 | 0–5, subject to the file version | Original interleaved little-endian triplets |
| 1 | Only positive modes 1 and 4 in v7 | All low bytes, then all middle bytes, then all high bytes |

For dimension `n`, an encoded integer `q[j]` has low byte at `j`, middle byte at
`n+j` and high byte at `2*n+j`, relative to the start of the base payload.
This is a permutation of the same `3*n` bytes, with no rounding or lossy change.
Mode 1's bases start at descriptor offset 4. Mode 4 retains the four-byte residual
bit count at offset 4, so its bases start at offset 8; its residual bitstream and
four zero guard bytes follow the `3*n` bases exactly as in v6.

The v7 writer emits layout 1 for modes 1 and 4. RAW mode 0, negative mode 2,
signed mode 3 and signed fractional mode 5 retain layout 0. A v7 reader accepts
both layouts under the constraints above. Layout 1 on any other mode or on an
older file is invalid. Unknown layout values and a nonzero byte 3 are rejected.
All descriptors, base bytes, residuals and guards must fit within their own
frame; bytes in a following valid frame cannot complete a truncated vector.

## Framing and transactions

The 16-byte length/hash frame header, kind-4 commit marker and kind-6 grouped
INSERT frame are unchanged. V7 adds no frame kind. The existing conservative
256 KiB grouped-frame bound remains valid because vector sizes are unchanged.
Single rows and large batches retain their existing admission rules.

Statement failure restores its starting boundary and preserves earlier
successful statements in the same transaction. ROLLBACK restores transaction
visibility. COMMIT still appends its marker and calls `fdatasync` before sending
success. Recovery replays complete committed groups and truncates the uncommitted
or incomplete suffix; the new byte layout does not change that ordering.

## Direct high-byte screening

For an eligible table, Q7 screening reads the existing high-byte plane directly
from the mapped file instead of retaining a duplicate byte code per coordinate.
The path requires AVX-VNNI, 32–512 dimensions divisible by 32, at least 256 visible
rows, compact offsets, supported predicates and a common coarse scale across
all visible positive mode-1/mode-4 vectors. Unsupported or mixed layouts/scales
use the existing Q4/Q7 or exact scan paths. The engine records the most recent
failed direct admission, avoiding repeated full-table eligibility scans for
that table on successive queries. Visibility changes clear that record.

For mode 1 the coarse step is `2^(scale+16)`; for mode 4 it is `2^(E-134)`.
Code `c` is the stored high byte. Its reconstruction center is
`(c+0.5)*step`. Each source radius is measured from the original stored float32
values and rounded outward; it includes discarded low bytes and any fractional
residual. Query normalization retains clipping error in its own radius. An
integer code distance rejects a row only beyond the conservative combined bound.
Equality and uncertain/nonfinite bounds retain the candidate for exact distance
evaluation. Final selection and ordering use double distance and the primary key.

Four-row SIMD screening combines integer distance and the same outward radius
comparison in one AVX-VNNI routine. Prefetches target validated high-byte spans
within the current row group. The index keeps compact offsets, integer statistics
and per-row radii within the existing 2 MiB budget, including shared row/group
metadata. Every mutation or transaction boundary invalidates the cache before
any write, truncation or remapping. No vector answers or previous query results
are stored in this index.

## Seven-bit coded VNNI screening

The non-direct Q7 path also has a fused four-row AVX-VNNI routine. It retains
the existing seven-bit codes (`0..127`), center 64, shifted query bytes, source
statistics, query norm and residual radii. The dot products, four independent
horizontal reductions and outward radius comparisons execute in the same ISA
routine. No persistent bytes or vector precision change.

The loop reads the existing padded `stride`, rather than the logical dimension.
Source padding is zero and contributes zero even though shifted query padding
is -64. The maximum squared integer distance is `512*127^2 = 8,258,048`, within
int32; non-saturating VNNI dot products preserve the original exact integer sum.
Final double-distance selection, primary-key ties and the scalar tail are
unchanged. This path allocates no additional code copy or query-result cache.

The normal dispatch first retains the direct path, then selects coded fusion
only for a non-wide index when the existing runtime detector reports AVX-VNNI.
That detector checks OS-enabled AVX2 support before CPUID leaf 7/subleaf 1.
An AVX2 machine without AVX-VNNI uses the unchanged AVX2 coded path. Machines
without AVX2 bypass Q7 in the engine. ISA-specific routines have local target
attributes; no global AVX/VNNI compiler flag is introduced.

## Validation

The portable repository tests check both byte layouts against independent
arithmetic encoding/decoding, float32 bit preservation, rounding modes, FTZ,
guard pages, malformed descriptors, frame-local truncation, grouped admission,
statement rollback, SIGKILL and legacy read/write compatibility.

The new `coded_q7_regression` test exercises the actual fused method and
ordinary dispatch, every dimension 32–512, zero padding, equal and nearby
thresholds, clipping, infinite residuals, guard pages and independent integer
and scalar-bound oracles. `coded_q7_fallback_regression` compiles the same source
with a target-local VNNI-disable definition. Only the normal target permits a
missing-ISA skip; the release host must execute the AVX2 fallback target.
The standalone optimized and sanitizer runs are recorded separately from the
production database runtime tests.

Release qualification also runs the unchanged 20 public cases, JSONL and cache
regressions, 35 ordinary plus 35 fractional crash scenarios, the complete CTest
suite and datasets larger than 128 MiB under a 128 MiB/no-swap container limit.
A release receipt must identify the precise tested image, source and binaries;
the planar base's passing receipt alone does not certify a later coded build.
These checks do not guarantee an official score.
