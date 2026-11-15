# Guarded Q7 screening and packed survivor hints

This note describes the guarded Q7 coding interval implementation. It preserves
the original final distance and primary-key ordering and makes no official
score prediction. See validation-20261116g.md for measured benefits and limitations.

| File | SHA-256 |
| --- | --- |
| `src/engine.cpp` | `533eb3df79cbd1e55727b28258528fe6471b5ba1ab95ba05bd32aae0bb00cebe` |
| `src/q7_screen.hpp` | `a63761f37f3a3ee9c1bdc51f52019eca7a5e4e0159655183a2d17eea99d03e73` |
| `src/packed_vector.hpp` | `6cbc2d697cba89f52ae7d601a209a8fd759799251fd4eba3a5f3fe476da99c16` |

## Contract and arithmetic assumptions

Q7 is an optional candidate-rejection index. It neither supplies final distances
nor caches query answers. Every Q7 survivor returns to the existing candidate
path: the float screen may reject it, and otherwise the original double kernel
computes its distance. The existing heap comparator and final ordering remain
`(double squared distance, primary key)`, ascending.
The public distance projection retains the existing square-root behavior.

The Q7 proof assumes IEEE-754 binary32/binary64, round-to-nearest arithmetic,
ordinary gradual underflow, correctly rounded basic operations and square root,
and the operation order in the reviewed sources. Builds must not introduce
fast-math reassociation or unreviewed contraction/reduction changes. AVX2 paths
are entered only after the existing runtime CPU check. This is not a guarantee
under arbitrary DAZ/FTZ settings or a caller-modified floating-point environment.
Those modes can change binary32-subnormal conversion or stored tiny radii and
are outside this proof. Changing the arithmetic environment requires a new
bound and corresponding eligibility or fallback handling.

Let `n` be the actual vector dimension, with `32 <= n <= 512`, and let
`u = 2^-53`. Define the mathematical error factor

```
gamma(k) = k*u / (1-k*u).
```

The implementation computes an upper bound `G(k)` on this quantity: `k*u` is
rounded upward, its positive denominator downward, and the quotient upward.
For these dimensions all relevant denominators are strictly positive.

For a nonnegative finite binary64 number, incrementing its bit representation
gives the next representable number toward positive infinity. The zero case
returns the smallest positive binary64 subnormal; other cases use `nextafter`.
Consequently `add_up`, `mul_up`, `div_up`, and `sqrt_up` enclose the corresponding
real operation from above under the stated arithmetic assumptions. `downward`
encloses from below. These are outward enclosures, not claims that the ordinary
rounded operation itself is already a bound. Overflow of an upper bound yields
infinity and cannot justify rejection; an unavailable bound retains candidates.

## Geometry uses the actual stored scale

Let `L` and `H` be finite binary32 coding-interval endpoints represented exactly
as binary64. They come from the bounded sampled interval with padding and global
clamping described in [Q7 clipping bounds](q7-clipped-screen.md), or from its
observed-range fallback. The sampled interval is adopted only when the observed
global span is strictly greater than twice its padded, rounded span. This is a
performance admission rule, not a premise of the residual proof. The index uses
the actual stored positive binary64 value

```
S = fl((H-L)/127).
```

All following real quantities are defined using that particular stored `S`:
`z_j = (x_j-L)/S` and `zq_j = (query_j-L)/S`. An ideal, unrounded version of the
scale is never substituted into the proof. Therefore the initial computation
of `S` does not require a separate ideal-scale correction. In real arithmetic,
with the same stored constants on both sides,

```
z - zq = (x-query)/S.
```

Distinct finite binary32 endpoints give finite positive `S`, between `2^-156`
and `2^123`. Source and finite query coordinates may lie outside `[L,H]`; codes
are clamped while the complete residual is retained. Their normalized magnitude
is below `2^285`. The smallest nonzero normalized coordinate is above roughly
`2^-272`, and residuals near a nonzero integer code are separated by ordinary
binary64 spacing. A 512-term normalized residual-square sum stays below
`2^580`, with nonzero terms far above binary64 underflow. Original-distance
differences, squares, and sums likewise stay in the safe binary64 domain.
These facts preserve the relative-error analysis without requiring an
inside-interval input. Small outward corrections retain their explicit
zero/subnormal behavior. See the clipping note for the endpoint construction
and the separate global-range metadata retained across regrouping.

## Source and query residual bounds

The code computes `zhat_j = fl(fl(x_j-L)/S)` and selects an integer
`c_j` in `[0,127]` by rounding and clamping. The proof needs the actual selected
code; it does not assume that a floating-point midpoint rounded in an ideal
direction. Two rounded normalization operations give

```
|zhat_j-z_j| <= gamma(2)*|z_j|
               <= alpha*|zhat_j|,
alpha = gamma(2)/(1-gamma(2)).
```

The implemented `alpha` is an outward upper bound, using `G(2)` and a downward
denominator. If `m = max_j |zhat_j|`, the normalization-error norm is bounded by

```
||zhat-z||_2 <= alpha*sqrt(n)*m.
```

Let `rhat` be the computed sum of the squares of `fl(zhat_j-c_j)`, and let
`R0^2 = sum_j (zhat_j-c_j)^2` in real arithmetic. The subtraction error occurs
twice after squaring, multiplication contributes one rounding, and a
nonnegative sum has at most `n-1` subsequent additions along a term's path.
The deliberately conservative `gamma(n+3)` covers this whole path; it is not
merely a bound for adding precomputed exact squares. In particular,

```
rhat >= (1-gamma(n+3))*R0^2.
```

The implementation stores

```
D = downward(1-G(n+3)),
R = add_up(sqrt_up(div_up(rhat,D)),
           mul_up(mul_up(alpha,sqrt_up(n)),m)).
```

Since `0 < D <= 1-gamma(n+3)`, the triangle inequality gives
`R >= ||z-c||_2`, including values clipped to an endpoint code. A source radius
above the finite binary32 maximum explicitly becomes positive infinity before
narrowing. Otherwise it is converted to binary32 and advanced one representable
value toward positive infinity, enclosing `R` even if the conversion rounded
downward. Conversion back to binary64 is exact under the stated environment.
An infinite source radius disables Q7 rejection for that row, or for a four-row
block that uses it in the maximum radius. A zero radius may become a small
positive bound; this only weakens rejection. The actual normalization residual
must never be replaced by the residual of a coordinate already clipped to
`[L,H]`.

The query uses exactly the same residual construction, retaining its radius
`Rq` in binary64. Quantizing the query does not eliminate its error term.
Both `Rs` and `Rq` are required. A nonfinite query radius makes Q7 ineligible.

## Exact integer distance and AVX2 range limits

For source code `c_j` and query code `q_j` in `[0,127]`, store

```
A_source = sum_j (c_j*c_j - 128*c_j)
A_query  = sum_j q_j*q_j
shift_j  = q_j-64
dot      = sum_j c_j*shift_j
B        = A_source + A_query - 2*dot
         = sum_j (c_j-q_j)^2.
```

The first operand of `maddubs` is the unsigned source byte; the second is the
signed query byte. Their order matters. The relevant ranges for `n <= 512` are:

| Intermediate | Range or bound |
| --- | --- |
| One unsigned/signed product | `[-8128,8001]` |
| Adjacent pair in `maddubs` | `[-16256,16002]`, inside signed 16 bits |
| Pair addition by `madd_epi16(...,1)` | `[-32512,32004]` |
| Complete `dot` | `[-4161536,4096512]` |
| `A_source` | `[-4096*n,0]` |
| `A_query` and final `B` | `[0,16129*n]`, at most `8258048` |

Saturation is therefore inactive. Lane accumulators, horizontal reductions,
`2*dot`, and even independent worst-case bounds for the final expression remain
inside signed 32 bits. Conversion of `B` to binary64 is exact. A negative `B`
indicates an implementation error and is not silently clamped.

The owned code stride is rounded up to a multiple of 32. Padded source and
query codes are zero; padded shifted query bytes are `-64`, so their product
with source zero contributes zero. Statistics include only real coordinates.
AVX2 reads stay inside these owned padded arrays, including odd dimensions.
The four-row kernel maintains four independent integer accumulators and only
shares query loads; it computes the same four `B` values as the single-row
kernel. Increasing the dimension limit requires rechecking all these bounds.

## Relating the rejection test to the original double heap

Let `C = sum_j (x_j-query_j)^2` be the real squared distance of the exact
binary32 values. Let `dhat` be the original double kernel's result for that row.
The heap threshold `T` is a `dhat` value, not the real `C`. Exact conversion of
binary32 coordinates to binary64 introduces no initial conversion error. The
original subtraction, square, lane accumulation, horizontal combination, and
tail additions form a nonnegative reduction with a path no longer than the
conservative bound above. Hence

```
dhat >= (1-gamma(n+3))*C.
```

For any candidate that could improve or tie the distance threshold, `dhat <= T`.
It follows that `C <= T/D`. By the triangle inequality and stored-scale identity,

```
sqrt(B) = ||c-qcode||_2
        <= sqrt(C)/S + Rs + Rq
        <= sqrt(T/D)/S + Rs + Rq.
```

The actual implementation constructs the right side outward:

```
N = add_up(div_up(sqrt_up(div_up(T,D)),S),Rq)
U = mul_up(add_up(N,Rs), add_up(N,Rs))
reject only when double(B) > U.
```

The addition is computed once and reused for the square in the source. By
contraposition, rejection proves `dhat > T`. In particular, a candidate with
`dhat == T` cannot be rejected by Q7, even when its primary key is smaller than
the current worst key. Equality of `B` and the conservative bound is retained.
Every survivor uses the unchanged comparator, including the primary-key tie
rule; no approximate distance is ever inserted into the heap.

The first 32 selected rows bypass Q7; additional rows also bypass it while the
heap is not full. They still use the original candidate path. These rules seed
the threshold without assuming that the early rows are good or query-specific.

## Four-row shared bound

For each complete four-row group, the implementation computes four exact code
distances, takes `Rmax = max(Rs_0,...,Rs_3)`, and constructs one upward bound
from the heap threshold at that block's entry, `T_entry`.

For ascending TopK, a full heap's worst squared distance is nonincreasing.
Therefore `T_entry >= T_current` for each later row in that block. Also
`Rmax >= Rs_i`. Substituting both larger values can only enlarge the right side
of the rejection inequality. Strict `B_i > U_block` remains sufficient to
prove that row cannot improve the current heap. It can retain extra rows, but
cannot remove a required row.

Rows are considered in their original traversal order. Batch state resets at
each selected ordinary-column group; four-row loads occur only when four rows
remain. One-to-three-row tails use the single-row path and refresh the current
threshold as needed. A block is never formed while seeding or before the heap
is full, so uninitialized batch distances cannot be consumed.

## Visibility, shared layout, and fallbacks

Q7 is attempted only after the existing Q4 probe has marked that table's
current visibility generation weak. The probe is an observed runtime cost
decision, independent of table names, input distributions, query seeds, or
expected answers. Q4's partial heap is cleared before falling back, so scanning
again does not duplicate partial candidates.

One shared row-reference array contains primary key, row offset, and vector
offset; Q4 and Q7 do not keep competing row maps. Q7 code/statistic/radius slot
`i` always describes shared row slot `i`. Any regrouping sorts the references
first and then rebuilds all code slots. The original visible table map is the
source of these references, including changes visible inside a transaction.

Only an unfiltered scan or one reusable equality predicate on a non-primary,
ordinary column can use the grouped Q7 layout. Reuse is observed by column via
the existing bounded scan-cache probation entries. Group comparisons use the
same signed-integer or byte-string comparison as the existing predicate path.
A binary search chooses the matching complete group; an absent value produces
an empty selection. An unsupported/different grouping, compound predicate,
range predicate, primary-key lookup, or descending order uses the existing
execution path, without applying an unsuitable group map.

Other admission requirements include AVX2 availability, 32–512 dimensions, at
least 256 visible rows, 32-bit representable cached offsets, a bounded table
name, a nonconstant finite source range, and sufficient index capacity.
Finite out-of-interval query coordinates remain eligible through their complete
residual bound. Nonfinite coordinates, unavailable finite query bounds, or
unsupported dimensions decline Q7. Queries that decline Q7 do not consume an
incomplete Q7 heap. Original persistent offsets remain 64-bit; only an admitted
auxiliary index narrows them after checking the file-end bound.

Every non-SELECT statement invalidates optional caches before changing state;
the borrowed INSERT path does so explicitly as well. This includes BEGIN,
COMMIT, ROLLBACK, mutations, and statements that later fail. Failed-statement
undo/truncation therefore cannot leave a usable index referring to discarded
offsets. A syntax failure before statement execution changes no visible data.
Restart creates fresh optional state after recovery. Cache invalidation advances
the generation, and the wraparound case clears per-table weak-generation marks.
Some cleared containers may retain allocation capacity; invalidation guarantees
that their old content is unusable, not that all allocator pages are returned.

Changing the indexed table releases Q7's payload and the shared layout before
another table uses the slot. An active same-table Q7 representation prevents
the Q4 path from mistaking the shared references for valid Q4 codes. An optional
build is published only after all row codes are filled. Budget failure or caught
allocation failure leaves the original scan available and suppresses repeated
failed Q7 construction for that visibility generation.

## Capacity and resource accounting

Q4 retains its existing 1 MiB admission limit. Q7 uses a separate explicit
2 MiB coarse-index limit, with Q4 and Q7 code payloads mutually exclusive.
Before a Q7 build or regroup, the old payload is released. The builder streams
one source row at a time through at most 512 floats; it does not use the test
helper that accepts a full `vector<vector<float>>` table copy. The interval
sampler visits at most 8,192 coordinates in whole rows, using four streaming
extrema and bounded scalar metadata. It allocates no sample array and adds no
persistent index payload. Its padding is clamped against the true global range,
which remains separate from the Q7 coding interval across regrouping.

Q7's checked byte expression is

```
codes.capacity()
+ 4*source_stat.capacity() + 4*radius.capacity()
+ sizeof(ScanRow)*shared_rows.capacity()
+ sizeof(Q4Group)*shared_groups.capacity()
+ 65536
<= 2*1024*1024.
```

The 64 KiB allowance covers bounded scratch/query objects, scalar metadata,
names, and sorting-stack work in the supported build. Prechecks avoid size
overflow and reject impossible row counts before payload allocation; actual
vector capacities are checked again before population. Groups are counted
before reserving their array. If only a high-cardinality grouping would exceed
the cap, the references return to physical order and an ungrouped Q7 index is
retained; that filter uses the original scan-cache path. It never uses a partial
group table. A full capacity failure discards the optional Q7 state.

The existing scan cache is independent: at most 16 entries and 1 MiB of retained
row-array payload, with bounded predicate/name metadata. Its preexisting build
path constructs a new bounded entry before eviction, so an additional temporary
row array can coexist with retained entries. Thus “2 MiB coarse index plus
1 MiB scan cache” is not a hard 3 MiB bound on all instantaneous allocations,
allocator residency, database state, mapped pages, or process/cgroup memory.
Container capacity accounting cannot substitute for measured process and
cgroup resource gates. This change does not alter the on-disk format or append
extra index records; it does not imply that physical I/O is invariant.

## Packed-only prefetch interaction

The candidate retains packed-only survivor prefetch hints.

The reviewed combination also issues Q4 prefetch hints only after a successful
build confirms every referenced vector uses a packed descriptor. Hints visit
only unchanged conservative-mask survivors; the subsequent candidate traversal
uses the identical mask and row order. Offsets 128, 256, and 384 require at least
64, 96, and 128 coordinates respectively, keeping those addresses within even
the shortest packed span. The hints do not modify data or bound arithmetic.

The prefetch flag may remain stored across invalidation or a Q7 regroup, but
only a valid nonempty Q4 representation reads it. Same-table Q7 prevents that
path, and a later successful Q4 build recomputes the flag. No old flag can turn
the Q7 shared layout into a valid Q4 payload.

The companion numerical, runtime-visibility, recovery, and resource tests are
independent checks of these invariants. The clipped numeric regression supplies
coding intervals independently of sampling and checks huge/tiny finite inputs,
infinite source radii, exact-threshold equality, and primary-key ties. Finite
out-of-interval queries are expected to remain eligible; NaN, infinity, and
dimension mismatch are not. These checks do not extend the stated floating-point
environment contract. Core timings, complete JSONL/Docker
measurements, and competition results are different measurements and belong
in their separate reports. This design note changes no Agent Prompt material
and promises no particular online score.
