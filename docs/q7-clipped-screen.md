# Q7 coding intervals with complete clipping residuals

This candidate guarded variant makes the Q7 coding interval less sensitive to isolated
source extremes. It changes auxiliary codes and their certified error radii. It does
not change stored vectors, the exact distance kernel, heap ordering, or the
distance values returned to the client.

## Bounded interval selection

After the shared visible-row layout and its groups have been established, the
builder samples whole rows from that layout. For `N` rows and dimension `d`,

```
R = min(N, floor(8192 / d))
sample_position(s) = floor(s * (N - 1) / (R - 1)),  0 <= s < R.
```

The first and last rows are included. Every coordinate of each sampled row is
visited. Existing Q7 admission requires `N >= 256` and `32 <= d <= 512`, so
`16 <= R <= 256`, the positions are distinct, and the denominator is nonzero.
At 128 dimensions this samples 64 whole rows, or 8,192 coordinates.

Four streaming doubles retain the smallest two and largest two sampled values.
Order statistics count duplicate values: this removes one occurrence at each
end, not every occurrence of the minimum or maximum. Let those values be `A`
and `B`, and retain the visible table's true extrema as `data_lo` and `data_hi`.
If `A` and `B` are finite and strictly ordered, compute

```
padding = (B - A) * 0.125                 // binary64
sampled_lo = float32(max(data_lo, A - padding))
sampled_hi = float32(min(data_hi, B + padding))
if data_hi - data_lo > 2 * (sampled_hi - sampled_lo):
    L, H = sampled_lo, sampled_hi
else:
    L, H = data_lo, data_hi
```

The implementation represents these binary32 endpoints exactly as binary64.
Clamping precedes narrowing, preventing float32 overflow. Monotone
round-to-nearest conversion preserves
`data_lo <= sampled_lo <= A < B <= sampled_hi <= data_hi`, because all four
input endpoints are representable binary32 numbers. Thus adjacent or subnormal
sample endpoints cannot collapse into a zero-width coding interval. Invalid or
constant sampled second extrema retain the observed global interval.

The strict span comparison is a performance admission rule: a new interval is
adopted only when its padded, rounded span is less than half the observed
global span. Equality keeps the original interval. No correctness argument
depends on this ratio or on the sample being representative. Both branches
use the same complete residual construction, and all finite queries remain
eligible subject to the existing finite-bound checks. Retaining the original
interval therefore does not promise an identical instruction path or runtime
to the earlier implementation, particularly for out-of-interval queries.

`q4_lo` and `q4_hi` continue to hold the actual observed global extrema for the
current visibility generation; `q7_index.lo` and `q7_index.hi` hold the coding
interval. A first build obtains the actual extrema from the Q4 layout or a full
visible-table scan. After Q7 construction it saves the actual extrema back to
the shared fields. Regrouping may change sample positions and the coding
interval, but always clamps against the same true range, rather than a previous
sampled interval. All row codes and radii are rebuilt for the new layout.
Mutation invalidation makes subsequent builds recompute extrema for new data.

Sampling is a performance heuristic. It need not contain all extrema or be
representative to preserve correctness. Every row, including unsampled rows,
receives a radius computed from its complete original vector.

## Codes and residuals

Use the actual stored binary64 scale `S = fl((H - L) / 127)`, not an ideal
unrounded scale. For a source or query coordinate `x`, define

```
z = (x - L) / S                         // real arithmetic
zhat = fl(fl(x - L) / S)                // implemented normalization
c = clamp(floor(zhat + 0.5), 0, 127)    // implemented integer code
```

The residual calculation uses `zhat - c`. It does not clip `zhat` to the coding
interval before measuring that difference. Consequently an out-of-interval
value can have a large residual even though its code is an endpoint.

Queries are checked for the correct dimension and finite coordinates. A finite
coordinate outside `[L,H]` no longer makes a Q7 query ineligible. An unavailable
finite query-radius bound still declines Q7.

## Arithmetic domain and outward bounds

The proof retains the existing IEEE binary64 round-to-nearest assumptions and
the existing build without fast-math reassociation. It does not claim support
for arbitrary rounding modes or enabled FTZ/DAZ modes.

`L` and `H` are distinct finite binary32 values represented exactly in binary64.
The positive stored scale lies between `2^-156` and `2^123`. Finite binary32
coordinates therefore have normalized magnitude below `2^285`, even when far
outside the coding interval. Nonzero normalized coordinates are above roughly
`2^-272`. With at most 512 dimensions, normalized residual-square sums remain
below `2^580`; their nonzero terms remain far above binary64 underflow. Residuals
near a nonzero integer code are separated by ordinary binary64 spacing.
Clipping thus expands the domain without invalidating the relative-error
analysis for normalization, subtraction, squaring, and accumulation.

Let `u = 2^-53`, `gamma(k) = k*u/(1-k*u)`, and
`alpha = gamma(2)/(1-gamma(2))`, all bounded outward in the implementation.
For `m = max(abs(zhat_j))`, the same normalization bound holds:

```
||zhat - z|| <= alpha * sqrt(d) * m.
```

If `rhat` is the computed sum of `fl(zhat_j-c_j)^2`, the existing conservative
`gamma(d+3)` covers residual subtraction, squaring, and summation. With the
existing downward denominator `D <= 1-gamma(d+3)`, outward arithmetic constructs

```
R = sqrt_up(div_up(rhat, D))
    +_up mul_up(mul_up(alpha, sqrt_up(d)), m).
```

This gives `R >= ||z-c||`. The proof depends on the actual code and complete
residual, not on coordinates lying inside the interval. Source radii are
rounded upward to binary32; query radii remain binary64.

## Radius overflow and rejection

A source radius larger than the finite binary32 maximum becomes positive
infinity explicitly, before a narrowing conversion. It must not be saturated
to the largest finite float. An infinite radius makes the Q7 exclusion bound
infinite, so that row cannot be rejected by Q7. For a four-row block, the maximum
source radius is used; one infinite radius consequently disables Q7 rejection
for that entire block. Surviving rows continue through the existing candidate
path.

For source code `c`, query code `q`, exact integer squared code distance `B`,
query radius `Rq`, source radius `Rs`, and the original double heap threshold
`T`, the existing outward construction is unchanged:

```
N = add_up(div_up(sqrt_up(div_up(T, D)), S), Rq)
U = mul_up(add_up(N, Rs), add_up(N, Rs))
reject only when B > U.
```

The shared stored-scale identity `(x-L)/S - (query-L)/S = (x-query)/S` and the
triangle inequality establish this bound for clipped and unclipped values
alike. The exact-kernel denominator relating `T` to real squared distance also
remains unchanged. A row whose original double distance equals `T` is retained,
including a tied row with a smaller primary key. Integer codes never supply a
heap distance or an output distance.

## Capacity and validation

The sampler allocates no coordinate array. Its four extrema occupy 32 bytes,
with bounded loop metadata; it visits at most 8,192 coordinates per build. It
uses the existing vector access path and its existing bounded decode cache.
The 2 MiB Q7 capacity expression and 64 KiB scratch allowance are unchanged.
The builder still encodes every visible row through one scratch vector of at
most 512 floats. These component bounds do not substitute for measured process
or cgroup memory, including mapped pages.

The clipped numeric regression supplies intervals independently of the sampler
and checks full residual enclosures using long double. It covers huge and tiny
finite coordinates, narrow intervals, finite out-of-interval queries, infinite
source radii, scalar and four-row rejection, equality at the exact-kernel
threshold, and reversed-arrival primary-key ties. It also retains the existing
integer-distance, padding, and guard-page checks. The former assertion that
every out-of-interval query must decline Q7 must instead distinguish finite
clipped queries from nonfinite inputs.
