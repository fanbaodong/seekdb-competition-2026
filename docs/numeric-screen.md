# Conservative distance rejection

The screen changes work performed, not the distance accepted by the heap. Let
`D` be the existing double squared-distance kernel result for a candidate and
`T` the worst retained double result. The numeric heap compares `(D, primary key)`;
equal distances retain the smaller primary key. The screen is used only for
ascending queries, a full heap, SSE2 or AVX2, and dimension `32 <= n <= 4096`.

The implementation computes a float32 squared sum `rough`. It rejects only if
`rough` is finite and

```
double(rough) > T * F + A
F = 1 + 8 * (n + 4) * FLT_EPSILON
A = 16 * n * FLT_MIN
```

`FLT_EPSILON = 2^-23`; `FLT_MIN = 2^-126` is the smallest normal, not the
smallest subnormal. Everything else falls back to the unchanged double kernel.
The comparison is strict. An inconclusive boundary cannot eliminate a candidate
that might win through the primary-key tie rule. Descending, smaller/larger
dimensions and CPUs without SSE2 do not use this screen. AVX2 uses two 8-lane
accumulators; SSE2 uses two 4-lane accumulators and its own reduction. Both paths
use fewer than `n+8` rounding factors and the same conservative bound below.

## Error budget and assumptions

This is an intentionally loose bound for the specific compiled path. Inputs are
finite stored float32 values; conversions to double are exact. The normal
execution environment uses round-to-nearest, with no fast-math or FMA contraction.
The program does not enable denormals-are-zero or change the floating-point
environment; preservation of float32 inputs during double conversion is assumed.
SSE2/AVX2 subtraction, multiplication and addition are separate operations. The
vector reduction and scalar tail are explicitly included. Changing precision,
compiler arithmetic options or the reduction requires revisiting this argument.

Let `S = sum((x_i - q_i)^2)` in real arithmetic, `u32 = 2^-24`, `u64 = 2^-53`,
`m = FLT_MIN`, and `gamma(k,u) = k*u/(1-k*u)`. A conservative bound for the current
path, when its float result is finite, is

```
rough <= (1 + gamma(n+8,u32)) * S + 8*(n+8)*m
D     >= (1 - gamma(n+8,u64)) * S
```

The first inequality covers subtraction and squaring as well as summation; it
does not treat a rounded partial sum as an exact lower bound. For ordinary
normal operations each path contributes fewer than `n+8` rounding factors.
Subnormal output or flushed tiny operands introduce absolute errors. A loose
subtraction model is `|fl(x-q)-(x-q)| <= u32*|x-q| + 2*m`. In the square, the
cross term can be absorbed into an additional relative factor plus an absolute
term using `2*a*b <= u32*a*a + b*b/u32`. Since `m*m/u32 << m`, fewer than four
relative factors and a few multiples of `m` suffice before summation. Summing
the nonnegative squares and their absolute errors gives the generous
`8*(n+8)*m` budget. Nonfinite subtraction/squares/sums cause fallback, not rejection.

The double reference has no overflow or underflow in this domain: finite
float32 differences are at most about `2^129`, a nonzero difference is at least
`2^-149`, and at most 4096 squares are summed. It still has rounding error,
which is why its lower relative bound is included.

Combining the two inequalities bounds `rough` in terms of the actual double
reference `D`. Over the enabled range, `F = 1 + 16*(n+4)*u32` exceeds
`(1+gamma(n+8,u32))/(1-gamma(n+8,u64))` by a wide margin; `A` exceeds the absolute
budget. The remaining slack also covers the two round-to-nearest double
operations evaluating `T*F+A`. Therefore a candidate with `D <= T` cannot pass
the strict rejection condition. Equality is retained for exact comparison.

The participant's algebraic alternative, `L=max(0,(rough-epsilon)/(1+delta))`,
is valid over real numbers given a complete upper-error inequality. A floating
implementation would additionally need conservative rounding of `L`; the code
uses the upper-threshold form above instead. A sum-only `gamma_n` or an empirical
fixed `1e-5` margin is not this bound.

## Verification and limits

`query_regression` exercises normals, adjacent float values, subnormals, huge
values and random finite float bit patterns, as well as an independent
long-double full-sort oracle. The recorded final run checked 14,400 actual
screen rejections and 1,526,773 total assertions. Tests support implementation
checks; they do not replace the arithmetic argument.

Three concrete traps are retained: float-square overflow; finite small terms
rounded away from a large sum; and a 4096-dimensional example where a fixed
`1e-5` rejection margin drops the true winner. All pass through the actual
database, including tie/primary-key handling. The screen has no data-dependent
quality/recall setting and no precomputed answers. The proposed adaptive
hit-rate switch is not implemented.
