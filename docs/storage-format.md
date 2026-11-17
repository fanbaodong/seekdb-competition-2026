New databases now use [MVDB0006](storage-format-v6.md). The legacy MVDB0005
layout below remains readable and keeps its original encoding for new writes.

# MVDB0005 lossless vector storage

New databases use the eight-byte header `MVDB0005`. Opening an existing
`MVDB0001` database retains its original encoding for both reads and writes;
there is no implicit migration. An old implementation can therefore reopen an
001 database updated by the new implementation. An old implementation must
reject a new 005 database. This compatibility does not mean that an old engine
can read the new format.

## Vector representation

The outer frame format, schema records, transaction boundaries, checksums and
commit markers are unchanged. Each 005 vector has a four-byte descriptor:

| Byte | Meaning |
| --- | --- |
| 0 | Codec: 0, 1, 2 or 3 |
| 1 | Signed binary exponent; used by codecs 1–3 |
| 2–3 | Reserved; both must be zero |

The descriptor is followed by the number of coordinates declared in the schema.

| Codec | Coordinate payload | Reconstructed value |
| --- | --- | --- |
| 0 | Original four-byte float32 bit pattern | Unchanged |
| 1 | Three-byte unsigned integer `u` | `u × 2^exponent` |
| 2 | Three-byte unsigned magnitude `u` | Convert integer `-u`, then scale |
| 3 | Three-byte signed two's-complement integer `i` | `i × 2^exponent` |

Integers and float32 payloads use little-endian byte order. Codecs 1 and 2 use
magnitudes from 0 through `2^24−1`; codec 3 uses `−2^23` through `2^23−1`.
Negation for codec 2 happens in the integer domain, so a stored zero reconstructs
as positive zero.

Compression requires at least eight coordinates, a common binary scale, and
exact representation of every coordinate within the selected integer range.
The exponent must be in `[-126, 104]`. Negative zero, subnormal inputs, and values
that cannot satisfy the range or precision requirements use RAW codec 0.
Non-finite inputs remain invalid under the existing input rules. Encoding is
determined entirely by stored values, independently of table names, query
answers, seeds or the evaluation environment.

For `n` coordinates, a compressed vector occupies `4 + 3n` bytes. RAW occupies
`4 + 4n`, so an incompressible vector pays four additional bytes. Compression is
data-dependent: binary-grid uniform values and some integer vectors fit well,
whereas many normally distributed values or float64 values subsequently rounded
to float32 require RAW. Arbitrary float32 data is not assumed to compress.

## Row access and numerical behavior

Encoding is chosen independently for each vector. A column may contain RAW and
compressed rows simultaneously, and UPDATE may change a row's codec.
`row_ref`, value decoding, predicate column traversal and quantized-index
construction use the descriptor to determine the actual column span.

Recovery checks each row against the end of its own frame payload. A truncated
field cannot borrow bytes from the following valid frame. Descriptor mode,
exponent, reserved bytes and field lengths are checked before accepting the row.
The same traversal supports a vector before, between or after ordinary columns.

Compressed values decode exactly to their original float32 values. The AVX2
distance kernel preserves the original double-precision operation and
accumulation order. Its final block uses bounded loads that do not cross the
encoded vector boundary. Final ranking and equal-distance primary-key ordering
use the exact distance path. Quantized and float32 screens only reject candidates
when their conservative bounds permit it; they do not supply final answers.
Decoding does not materialize a float32 copy of the entire database.

Undo records retain the original row offsets. Ordinary scan caches and quantized
indexes must be invalidated before any mutation changes visibility, including
borrowed-input insertion, failed statements and rollback.

## Commit and recovery

The confirmation order is unchanged:

1. Write complete frames and the commit marker.
2. Complete `fdatasync` successfully.
3. Return the successful commit response.

New-file creation also retains the header synchronization and parent-directory
`fsync`. Recovery replays complete, checksum-valid committed groups and truncates
the uncommitted tail. An explicit transaction killed before COMMIT is requested
does not become committed. After a commit request whose response was not
confirmed, recovery may retain the entire transaction or none of it, never a
partial transaction.

## Integer encoder equivalence

A nonzero normal float32 value is `(-1)^sign * M * 2^p`, with
`M = 0x800000 | fraction` and `p = exponent_bits - 150`. The selected scale is
`S = min(104, min(p + ctz(M)))`. The encoder retains the finite/zero checks and
requires `-126 <= S <= 104`.

Unsigned 24-bit magnitude fits exactly when `S >= p`. Signed positive magnitude
requires `S >= p+1`; a negative power of two may instead use `S=p` and magnitude
`2^23`. Other negative values require `S >= p+1`. The first pass collects these
requirements, so an accepted coordinate has `0 <= S-p <= ctz(M) <= 23`.
Consequently `N = M >> (S-p)` is exact and `N * 2^S = M * 2^p`; no significant
bit is lost. Signed negative values emit the low three bytes of `0u-N`, their
two's-complement representation. RAW emits the original four-byte payload.

This replaces floating-point `ldexp`/`trunc`/roundtrip work with complete integer
representability checks. `tests/codec_regression.cpp` independently retains the
original floating-point encoder and compares selected codec, exponent and every
encoded byte, plus decoded float32 bits, prefixes and consecutive appends.

## Verification

`tests/storage_format_regression.py` is an independent Python decoder and SQL
regression test. It takes a candidate executable and optionally an original 001
executable. It uses the existing `benchmark_protocol.py` helper and NumPy as
test-only dependencies; neither is a database runtime dependency.

```sh
python3 tests/storage_format_regression.py \
  --binary build/minivectordb \
  --legacy-binary /path/to/original-001/minivectordb \
  --output storage-format-result.json
```

Run the test on Linux or WSL. The legacy checks are explicitly marked as skipped
when `--legacy-binary` is omitted. Temporary database paths are created by the
test; no pre-existing experiment directory is required.

Coverage includes mixed codecs, vector column positions, RAW/compressed UPDATE,
rollback, a failed multi-row statement followed by commit of earlier work, 001
round-trip compatibility, old-engine rejection of 005, and malformed descriptors
or truncated rows with valid checksums. The decoder verifies fields and float32
bit patterns independently of production recovery code. Kernel checks compare
the original and decoded arithmetic bit for bit and place encoded tails against
an inaccessible guard page.

The isolated 005 candidate also passed 35 process-kill scenarios. These tests
check acknowledgment semantics, complete-or-absent recovery and independent file
decoding; they are not power-loss tests. Under a 128 MiB cgroup limit with no
swap, both a 184,892,640-byte compressed dataset and a 205,372,640-byte mixed
RAW/compressed dataset passed restart, exact tie-order queries and streaming
field verification with no OOM. These results describe local correctness and
resource tests, not an official score. Release validation must identify the
exact executable and image being tested.
