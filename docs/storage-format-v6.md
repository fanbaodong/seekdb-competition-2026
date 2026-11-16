# MVDB0006 lossless storage

This page describes the v6 format retained for existing databases. Fresh files
now use [MVDB0007](storage-format-v7.md); v6 files are not migrated on opening.

Files created by the v6 writer have the eight-byte header MVDB0006. Existing MVDB0001 and MVDB0005
databases continue using their original encodings for subsequent writes.
There is no implicit migration. Old executables reject a new-format file;
compatibility means new-reader/old-writer and old-reader/new-writes-to-old-file.

The existing 16-byte length/FNV frame header and kind-4 commit marker remain
unchanged. A successful commit still requires fdatasync before its response.
The existing exact packed modes 0–3 remain preferred.

## Additional vector modes

Modes 4 and 5 extend vectors that previously required RAW float32 storage.
They support 1–4096 coordinates and are selected only when the entire encoding
is smaller than RAW. Negative zero, nonzero subnormals, nonfinite values and
excessive exponent spreads use the original path. The SQL input layer
independently rejects nonfinite input.

| Field | Size | Meaning |
| --- | ---: | --- |
| mode | 1 byte | 4: unsigned base; 5: signed 24-bit base |
| E | 1 byte | Maximum original biased IEEE exponent, 1–254 |
| reserved | 2 bytes | Zero |
| residual_bits | 4 bytes | Little-endian total residual bit count |
| bases | 3 × dimension bytes | Little-endian integers |
| residuals | ceil(residual_bits / 8) bytes | Low significand bits, LSB first |
| guard | 4 bytes | Zero; explicitly part of the encoded span |

For a nonzero coordinate with biased exponent e and 24-bit significand m,
let s=0 in mode 4 and s=1 in mode 5:

    lost = E + s - e                 (0 <= lost < 24)
    q = sign * (m >> lost)
    r = m & ((1 << lost) - 1)
    step = 2^(E - 150 + s)
    value = sign * (abs(q) + r / 2^lost) * step

The leading one in m makes lost = 23 - floor(log2(abs(q))) recoverable from
each nonzero base. Positive zero has base zero and consumes no residual bits.
Reconstruction assembles the original IEEE sign, exponent and mantissa bits.

Validation checks descriptor, bounded dimension, inferred exponents, base
range, residual count, unused bits, guard bytes and current frame boundary.
The independent Python oracle reconstructs rational values, separately from
the production bit-assembly method.

A single decoded vector can be retained between screening and exact evaluation.
Its capacity is at most 4096 dimensions (16 KiB), keyed by file offset and width.
Every mutation/transaction boundary invalidates it. This does not cache the
full-vector dataset or query results.

## Conservative compressed screening

For admitted exponents 24–230, q * step is an exactly representable finite
normal float32 value. Omitting the residual truncates toward zero, with
per-coordinate absolute error less than step. Its vector error norm is at most
R = sqrt(n) * step.

For an exact heap threshold T, triangle inequality gives the expanded threshold:

    U = (sqrt(T * (1 + 1e-12)) + sqrt(n) * step)^2
    reject only if rough is finite and
    rough > U * (1 + 8*(n+4)*float_epsilon) + 16*n*float_min_normal

Construction of U rounds positive intermediate operations outward using the
existing q7 helpers. The extra double margin covers the exact kernel's
subtraction/square/accumulation error for at most 4096 finite float32
coordinates; its ordinary scalar path has fewer than 4100 rounding stages.
The larger existing float factor and absolute floor cover coarse SIMD
subtraction/square/sum error and tiny-input/FTZ effects.

Equality never rejects a candidate. Unsupported exponents, nonfinite rough
results and uncertain candidates use full decoding and the original double
distance kernel. Final membership and output retain the distance/primary-key
total order. Exact and ANN requests both return exact results.

## Bounded grouped INSERT frames

Kind 6 contains the table name, a uint32 row count, then schema-ordered rows.
All rows share one checksum. Recovery checks the frame boundary, declared row
count and absence of trailing bytes.

Only multi-row INSERTs with a conservative full-frame bound of at most 256 KiB
use this representation. The pre-allocation bound includes the header, table
and count, allows four UTF-8 bytes per VARCHAR scalar, and allows RAW vectors
including descriptors. Overflow, large schemas/batches, single rows and old
databases use the original path.

The group is constructed directly in the existing log buffer, without a second
whole-batch payload. Length and checksum are finalized after all rows validate.
Failed statements restore their starting boundary; earlier successful
statements in an explicit transaction remain available for later commit.
Commit markers, synchronization, undo handling and recovery truncation retain
their original semantics.

## Output serialization

Numeric rows are appended directly to a reusable per-row string instead of a
JSON array DOM per row. Integers retain int64 precision; strings use the original
JSON serializer. Floating values reuse the pinned vendored nlohmann conversion
routine, including negative zero. Differential tests compare complete row JSON
bytes with the old DOM serializer. Every response still flushes immediately.
