def workload(seed, n, nq):
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(n, 128)).astype(np.float32)
    queries = rng.normal(size=(nq, 128)).astype(np.float32)
    def literal(v):
        return "'[" + ",".join(format(float(x), ".9g") for x in v) + "]'"
    insert_batches = []
    for begin in range(0, n, 100):
        sql = "INSERT INTO t VALUES " + ",".join("(%d,%d,'row%d',%s)" % (i, i % 10, i, literal(vectors[i])) for i in range(begin, min(n, begin+100))) + ";"
        insert_batches.append(encode({"id": begin, "op": "execute", "sql": sql}))
    requests, truth = [], []
    source = vectors.astype(np.float64)
    ids = np.arange(n, dtype=np.int64)
    for i, query in enumerate(queries):
        group = (i//2)%10 if i%2 else -1
        vector = literal(query)
        sql = "SELECT id,L2_DISTANCE(v,"+vector+") AS d FROM t"
        if group >= 0:
            sql += " WHERE bucket="+str(group)
        sql += " ORDER BY d LIMIT 10;"
        requests.append((group, encode({"id": i, "op": "execute", "sql": sql, "search_mode": "exact"})))
        selected = ids if group < 0 else ids[ids%10 == group]
        delta = source[selected] - query.astype(np.float64)
        distances = np.sum(delta*delta, axis=1, dtype=np.float64)
        order = np.lexsort((selected, distances))[:10]
        truth.append((selected[order], np.sqrt(distances[order])))
    return vectors, insert_batches, requests, truth
