# Tiled integer screening for exact TopK

Repeated distance queries can reuse a bounded in-memory index over visible
rows. The engine arranges 32 rows together, with four consecutive coordinates
of each row in one integer lane. A query broadcast serves all 32 rows. On
AVX-VNNI processors a pair of tiles can share the broadcast. Single tiles
and older CPUs have AVX2, SSSE3 and SSE2 implementations.

The byte representation stores source coordinates on a 0–127 grid. The
compact representation uses 4-bit source codes and a finer query grid.
For compact codes the stored integer used in the distance formula is eight
times the nibble. The encoder computes each row's residual from that actual
integer, including the effect of clipping. Each tile retains an upper bound
on its largest residual. The byte representation is used on CPUs without AVX2.

When Q4 already rejects at least seven eighths of sampled rows, the engine
can keep it for a narrow neighborhood. It checks whether the observed Kth
squared distance fits within the dimensional error scale of a byte grid
and whether most sampled source rows require fractional reconstruction.
The guard is cleared when the table's query state is invalidated. Subsequent
queries still execute exact ranking and can retire an ineffective Q4 index.

The first pass computes integer distances and picks at most one seed per
lane inside the selected filter range. Their ordinary database distances
establish a heap threshold. The second pass visits the remaining eligible
rows whose integer distances pass the conservative bound. Equality passes
the screen, and the exact heap orders equal distances by signed primary key.
The query-local score array and padded rows are included in the 2 MiB index
budget. Bounds checks, unsupported filters and allocation fallback lead to
the existing exact scan.

The index stores row offsets into the MVDB0006 file. Data mutations and
transaction visibility changes invalidate the index. WAL framing, checksums,
commit synchronization and crash recovery use the existing storage code.

`tests/q7_tiles_regression.cpp` checks every available dot-product kernel
against row-wise integer distances. It checks the resulting TopK against
full sorting across partial tiles, odd dimensions, duplicate vectors and
several limits, including a limit larger than the filtered result set.
