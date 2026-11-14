# Exact 4-bit rejection screen

The Q4 index only rejects rows that cannot enter TopK. Surviving rows retain the
existing float rejection stage, original double squared-distance kernel, heap
comparator and final projection. Equal double distances retain primary-key
ordering. Quantized distances are never returned as results, and no query
answers are cached.

## Eligibility, layout and lifetime

The screen requires AVX2, ascending distance order, 32–512 dimensions, finite
float32 coordinates, at least 256 rows, representable 32-bit row offsets, a
nonconstant coordinate range and a query inside that range. Other requests use
the original path. A 1 MiB accounting budget covers padded code arrays, row
references, group records, one float radius per 32-row block and a 32 KiB
ancillary allowance. Other engine caches and allocator overhead are separate.

Construction is deferred until reuse is observed. Repeated single-column
equality predicates can group the shared code layout by an ordinary BIGINT or
VARCHAR column. Each group starts on a 32-row boundary. Unfiltered queries
visit all groups; supported equality queries visit the matching group. Other
predicates use the original path. Excessive padding falls back to an ungrouped
layout. Group metadata, row references, codes and radii have the same row order.

Every mutation and transaction boundary invalidates the index before execution,
including borrowed INSERT and operations that subsequently fail. The index
stores row offsets, coordinate codes and residual bounds, never borrowed SQL
strings or result rows. Storage decoding must reproduce the original float32
bits before construction or exact evaluation.

## Computed centers and residual radius

Assume round-to-nearest binary64 arithmetic without fast-math or reassociation.
Let u=2^-53 and gamma_k=k*u/(1-k*u). Let L,H be observed float32 coordinate
extrema and S be the stored double result of (H-L)/15. Every formula uses this
same stored S, rather than an idealized step.

For a coordinate x, define the real normalized value z=(x-L)/S and its computed
double value y. Normalization error satisfies |y-z|<33u, with normalized values
below 16. The four-bit code c is rounded from y and clamped to [0,15]. For each
row, accumulate its measured squared residual rhat=sum((y-c)^2) in double.

The existing slack is

```
sigma = 64*epsilon_double*(max(abs(L),abs(H))/S + 16).
```

It exceeds 2000u and remains below 4e-6 even for near-constant binary32 data.
The implementation stores the maximum of these upward row bounds for each block:

```
Rrow = upward_float(
    (sqrt(rhat)*(1+1e-10) + 4*sigma*sqrt(n))*(1+1e-10))
Rblock = max(Rrow).
```

`upward_float` converts to binary32 and advances one representable value toward
positive infinity. A gamma_(n+3) bound, below 5.8e-14 for n<=512, covers residual
subtraction, squaring and summation; the relative margins exceed it and square
root rounding. The additive slack covers both source and query normalization
errors, including its own arithmetic. Thus, writing yq for computed query
normalization and zq for real query normalization,

```
Rblock >= ||z-c|| + ||zq-yq||
```

for every actual row in that block. This is an upper bound on the measured
residual, not an average or a distribution assumption. Padding is not queried.
All nonzero binary32 coordinate differences, normalized residuals and their
squares remain representable in binary64; its arithmetic neither overflows
nor underflows over the supported domain.

## Integer lookup and block threshold

Let a be the stored double constant 0.55. Each query lookup entry is

```
entry(j,c) = floor(abs(yq[j]-c)^2 * a * (1-1e-10)).
```

The downward margin covers the expression's rounding. Entries below one become
zero. The sum B therefore satisfies B<=a*||yq-c||^2. Each entry is at most 123,
a byte-pair sum at most 246, and a 512-coordinate uint16 sum at most 62976.
An odd dimension has a zero extra coordinate. Each lookup table is duplicated
in both AVX2 lanes once per query; the two lane copies contain identical bytes.
Byte shuffles and integer accumulation preserve the exact integer sum per row.

Lookup construction evaluates four binary64 codes at a time using AVX2. It keeps
the scalar operation order: subtraction, square, multiplication by a,
multiplication by the downward margin, then floor. Squaring a signed difference
is equivalent to squaring its absolute value. Integer conversion and packing
are exact because every result is in [0,123]; no saturation occurs. Both AVX2
lanes receive the same sixteen bytes. The unused coordinate of an odd dimension
retains zero initialization. No FMA or algebraic reassociation is used. The
regression calls this production helper and compares every byte with the
original scalar expression before checking geometric and threshold bounds.

The triangle inequality gives sqrt(B/a)<=||z-zq||+Rblock. The reference ordering
is the original double kernel, not ideal real-number ordering. If that kernel's
result Dhat is no greater than heap threshold T, its real squared distance C
satisfies C<=T/(1-gamma_(n+3)). The actual comparison threshold is

```
N = sqrt(T)/S * (1+1e-10)
R = (N+Rblock)^2 * a * (1+1e-10).
```

The upward margins cover the original kernel's possible underestimation and
threshold arithmetic. Consequently Dhat<=T implies B<=R. Only strict B>R can
reject a candidate; equal double distances reach the primary-key tie rule.

The threshold is captured at the start of a block. Later heap thresholds can
only decrease, so this can retain extra candidates but cannot wrongly reject
one. After the initial effectiveness probe, unsigned 16-bit SIMD comparison
produces a survivor bitmask. Truncating a finite nonnegative R below 65535 is
equivalent to floor(R), and integer B>R is equivalent to B>floor(R). XOR with
0x8000 maps unsigned ordering to signed ordering for the SIMD comparison.
Packing and lane permutation restore row order before taking the bitmask.
The final partial block masks nonexistent rows; set bits are visited from low
to high, preserving the original row traversal order. Nonfinite or unsupported
thresholds conservatively retain all rows.

## Weak-screen fallback

Once the heap is full, the executor samples 128 screened rows. If fewer than 16
are rejected, it abandons Q4 for that table's current visibility generation.
The partial heap is cleared, the Q4 arrays are released, and the original scan
runs from the beginning. It uses physical-offset order when the original
candidate cache is available, otherwise the unchanged streaming path. No
partial candidate is retained, so restarting cannot duplicate or omit rows.

Later queries on that table and generation bypass Q4. Every non-SELECT operation
advances the generation and invalidates caches, permitting another trial. On
generation wraparound, all table markers are reset. Other tables have separate
markers; process restart discards this performance state. The heuristic may
forgo acceleration for a later query but cannot change visibility or ordering.

Independent regression coverage should compare SIMD sums and bitmasks with
scalar integer models, residual bounds with higher precision and rejection at
the original double boundary. It should include odd dimensions, uint16 lane
boundaries, exact thresholds, zero distance, extremes, subnormals, grouped
filters, mutations, rollback and restart. Changes to floating-point flags,
dimension limits, scaling or integer widths require rechecking these bounds.
