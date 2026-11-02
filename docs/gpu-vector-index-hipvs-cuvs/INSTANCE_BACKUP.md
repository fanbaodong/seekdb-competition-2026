# AMD ephemeral instance backup procedure

The team confirmed on 2026-11-03 that its current AMD workspace is automatically deleted every four hours, including its files. Treat the instance as temporary compute. Reopening a browser tab does not reset its lifetime.

- Keep source changes and test scripts locally before uploading them.
- After every build or experiment, download logs, exit codes, results, parameters, source/binary hashes, and dataset provenance. Preserve failed experiments too.
- During long tasks, save a log checkpoint locally at least every ten minutes. An archive still on the instance is not a backup: verify its local SHA256 and member integrity after download.
- Record the actual instance start time and expiration. If unknown, back up first. Reserve the final thirty minutes for completing work and downloading evidence.
- Keep versioned recovery archives for committed source and dependency instructions. Do not overwrite the only recoverable copy.
- Exclude credentials, credential-bearing URLs, authentication directories, and environment dumps.
- On connection failure, record the last verified local checkpoint and anything still only on the instance. Restore the download path before risking more irreplaceable work.

This workflow currently uses local source plus verified checkpoint downloads; it does not assume a continuously running cloud-to-local synchronization service.
