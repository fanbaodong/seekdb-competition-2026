# Exact 4-bit rejection screen

The Q4 index only rejects candidates that cannot enter TopK. Surviving rows use the existing float rejection stage, double squared-distance kernel, heap comparator and final ordering. Equal double distances retain primary-key ordering. Neither quantized distances nor cached query answers are used as results.

## Eligibility and lifetime

The screen requires AVX2, ascending distance order, 32–512 dimensions, finite float32 coordinates, at least 256 rows, representable 32-bit row offsets, a nonconstant coordinate range, and a query inside that range. Ineligible requests use the original path. A 1 MiB accounting budget covers padded code arrays, row references, group records and a 32 KiB ancillary allowance; other engine caches and allocator overhead are separate.

Construction is deferred until reuse is observed. A repeated single-column equality pattern may group the shared code layout by an ordinary BIGINT or VARCHAR column. Each group starts at a 32-row boundary. An unfiltered query visits all groups; a supported equality query visits its matching group. Other predicates retain the original path. Excessive group padding falls back to the ungrouped layout.

Every mutation and transaction boundary invalidates the index before execution, including the borrowed-INSERT path and operations that subsequently fail. Cached state contains row offsets and coordinate codes, not borrowed SQL strings or result rows. Storage decoding must reproduce the original float32 bits before either screening or exact evaluation.

## Coordinate lower bound

Assume the supplied build's round-to-nearest binary64 arithmetic without fast-math or reassociation. Let `u=2^-53` and `gamma_k=k*u/(1-k*u)`. Let `L,H` be the observed coordinate extrema and `S` the **stored double** value of `(H-L)/15`. All formulas below use this same stored `S`.

A normalized coordinate `z=(x-L)/S` lies below 16. Its computed value has error below `gamma_2*16 < 33u`; rounding before `floor(z+0.5)` adds less than `17u`. Therefore code `c` confines the exact normalized coordinate to `c ± (0.5+50u)`.

The implementation uses

```text
sigma = 64*epsilon_double*(max(abs(L),abs(H))/S + 16)
d = max(abs(query_normalized-c) - 0.5 - 2*sigma, 0)
```

Including rounding in its calculation, `sigma > 2000u`. Source-code error, query normalization error and evaluation of the distance expression together contribute less than `143u`. The subtraction of `2*sigma` covers this entire error, so the **computed** `d` is a lower bound on `abs(x-q)/S`. It also gives `d <= 14.5`, including endpoint queries.

These calculations remain finite at the supported extremes. Binary32 spacing bounds `maxabs/S` even for nearly constant data, keeping `sigma < 4e-6`. Nonzero binary32 differences and their squares are at least `2^-149` and `2^-298`, respectively; binary64 distance arithmetic therefore does not underflow. Maximum finite binary32 inputs and 512 terms do not overflow binary64 either.

## Integer lookup and accumulation

Let `a` be the stored double constant `0.6`. Each lookup entry is

```text
entry = floor(d*d*a*(1-1e-10))
```

The downward margin exceeds the multiplication and constant-representation errors. For values below one the entry is zero, including any underflow case. Hence every entry lower-bounds `a*(x-q)^2/S^2`; summing entries gives

```text
B <= a*C/S^2
```

where `C` is the candidate's real squared distance.

Because `d <= 14.5`, an entry is at most 126. A byte-pair sum is at most 252, and a 512-coordinate sum is at most 64512. Thus neither the byte addition nor the uint16 accumulation can wrap. The unused coordinate in an odd-dimensional pair has a zero lookup entry. AVX2 shuffles and integer accumulation preserve these exact integer sums for all 32 rows in a block.

## Preserving the original double ordering

The reference ordering is the existing double kernel, not an ideal real-number ordering. Write its candidate result as `Dhat`, and the current double heap threshold as `T`. Accounting for subtraction, squaring and accumulation gives a conservative error bound `gamma_(n+3) <= gamma_515 < 5.8e-14`. Therefore

```text
Dhat <= T  implies  C <= T/(1-gamma_515).
```

The actual comparison threshold is

```text
R = T*((a/S)/S*(1+1e-10)).
```

Its upward margin covers both the double kernel's error and rounding in the threshold's divisions and products. Combining the two bounds proves `Dhat <= T` implies `B <= R`. Consequently **only `B > R` permits rejection**. A candidate whose double distance is smaller or equal cannot be removed; equality reaches the original comparator and its primary-key rule.

## Weak-screen fallback

Once the heap is full, the executor samples 128 screened rows. If fewer than 16 are rejected, it abandons Q4 for that table's current visibility generation. The partial heap is cleared, the Q4 arrays are released, and the original candidate scan runs from the beginning. This uses physical-offset order when the original candidate cache is available, otherwise its unchanged streaming path. No candidate from the abandoned prefix is retained, so restarting cannot introduce duplicates or omit rows.

Each table records the generation in which its screen was found ineffective. Subsequent queries use the original path directly, without rebuilding the index or repeating the probe. Every non-SELECT operation, including transaction boundaries and borrowed INSERT, advances the visibility generation and invalidates caches, permitting a new trial. The wraparound case resets all table markers. Other tables have independent markers, and restarting the process also discards this performance state.

The 128-row/16-rejection rule is a performance heuristic, not part of the numerical proof. It may forgo a useful screen for a later query on an unchanged table; all such queries still use the original exact evaluator. Neither declining to screen nor discarding an unreported partial heap changes row visibility, double-distance ordering or primary-key ties.

Regression coverage should independently compare the SIMD lookup with scalar integer sums, the lower bound with higher-precision arithmetic, and rejection at the original double kernel's exact boundary. Endpoint, odd-dimension, maximum-sum, zero-distance, extreme/subnormal, grouped-filter and mutation/recovery cases exercise distinct invariants. Changes to compiler arithmetic flags, dimension limits, lookup scaling or integer widths require rechecking these bounds.
