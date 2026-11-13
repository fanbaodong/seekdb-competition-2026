# Bounded byte index for exact rejection

Historical design of commit 0ae4a16. This index was subsequently removed after
the participant reported a performance-score regression. It is not active in
the current engine; the historical proof and measurements are retained for audit.

This optimization was independently designed and measured by the Agent on
2026-11-13 after profiling the c493 baseline. It is not a participant contribution
or a continuation of the learning experiment. It changes the amount of work,
not the required exact result or recall setting.

For repeated ascending distance queries, the engine may build one table's
uniform 8-bit coordinate codes in at most 2 MiB. Original float32 vectors remain
in the mapped data file. The index contains no query results and creates no
additional persistent files. Construction is deferred until a second eligible
query. It is disabled without AVX2, outside dimensions 32–4096, for fewer than
256 rows, if the byte budget is exceeded, and for a constant coordinate range.
Point lookups do not build the index. Descending queries use the existing path.

All mutations and transaction boundaries invalidate the index and candidate
lists before changing visibility, including failed statements and rollback.
A restarted database reconstructs its normal committed row references and
rebuilds this optional index only if queried again. Quantization has no role in
the log format, recovery, commit synchronization or acknowledgement order.

## Rejection bound

Let `lo` and `hi` be the minimum and maximum visible stored coordinates, and
`s=(hi-lo)/255`, computed in double. Each coordinate `x` is assigned
`code(x)=clamp(floor((x-lo)/s+0.5),0,255)`. Only query coordinates within the same
range are eligible. An out-of-range query uses the original float screen and
double kernel; silently clamping it would invalidate the following argument.

Finite float32 inputs convert exactly to double. Their nonzero differences,
the scale and the intermediate values are normal finite double values. Under
round-to-nearest, subtraction and division introduce errors of a few double
ulps, and the normalized code coordinate lies in approximately [0,255]. The
0.5 rounding boundary and clamping therefore give the deliberately loose
coordinate reconstruction bound `|x-(lo+s*code(x))| < 0.501*s` in real arithmetic.
This includes scale and code computation rounding; it is not an assumption
that quantization is exact.

For n coordinates, each vector reconstruction error is at most
`0.501*s*sqrt(n)`. The triangle inequality gives

```
sqrt(sum((code(x_i)-code(q_i))^2))
  <= sqrt(S)/s + 1.002*sqrt(n)
```

where S is the true squared distance of the stored float32 vectors. The integer
sum is exact: differences are in [-255,255], signed 16-bit pair products fit
signed 32-bit lanes, and the total is at most `4096*255*255 = 266342400`.
The scalar tail does not read past the vector.

The heap still uses the pre-existing double squared-distance result D, with
primary-key ascending ties. For n<=4096 the double kernel's conservative
relative error bound is much less than 1e-10; its inputs cannot cause double
overflow or underflow. If a candidate's D could beat the full heap threshold T,
the following upper threshold safely covers the real distance and evaluation
rounding:

```
radius = sqrt(T)*(1+1e-10)/s + 1.002*sqrt(n)
bound  = radius*radius*(1+1e-10)
reject only if integer_sum > bound
```

The slack exceeds the double subtraction, squaring, reduction, square root,
division and bound-evaluation rounding budget. The strict comparison preserves
potential equal-distance winners. All candidates not rejected are computed by
the unchanged double kernel and compared by the same total order; final output
distances are also computed from the original stored vectors. There is no
fast-math, new FMA contraction, approximate admission or quantized output.

## Verification

The direct bound tests compare SIMD integer sums to an independent scalar sum,
check reconstruction errors with long double, and exercise threshold equality,
adjacent doubles, tiny/subnormal coordinates, adjacent large floats, both signs
of float32 maxima and arbitrary finite bit patterns. Database tests compare
full-sort truth across updates, deletes, failed inserts, transaction rollback,
restarts, table switching, constant data, out-of-range queries, scalar tails,
ties and descending queries. Large datasets retain the existing bounded-memory
scan fallback. These tests support the arithmetic argument and lifecycle checks;
they do not replace the official hidden tests.
