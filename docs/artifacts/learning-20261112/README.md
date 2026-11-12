# Evidence archive

The scored input is the single `agent/conversation.json`; this directory is
supplemental reproducibility evidence, not an instruction to the grader to read
more files. Participant text files preserve actually received responses.
Agent-authored scripts, explanations and results are identified as such.

- `release-context.json`, `release-*`, `official-public-release/` and
  `transaction-final.json` describe the final image `67f2c2ef...` and binary
  `1635332204...`. They are the release checks.
- `memory-recheck.json` and `recheck_memory.py` document the flagged memory
  pair and the external-observer recheck; this sample is not pooled with the
  five-round benchmark.
- `docker-protocol.json`, `docker-protocol-final-five.json`, `core-final-five.json`
  and files named `*-final.json` without the `release-` prefix are earlier
  development stages. Their image/binary identities are preserved; their
  numbers are not relabeled as final-image results.
- Cache/precision experiments record predictions, actual comparisons, temporary
  negative controls, and subsequent changes. `transaction-initial.json` is the
  earlier crash experiment referenced in the participant's first reflection.
- `actual-questions.json` contains the actual asked questions. The material
  builder preserves participant messages and separately labels compiled Agent
  technical annotations. It groups by development topic, not global wall-clock
  order, and does not self-assign scores or count repeated tests as new instances.
- `build_material.py` records the packaging procedure and validates original
  participant text, artifact hashes, string excerpts and the 128 KiB cap.
  It expects the original local workspace layout and baseline HEAD, so it is an
  audit script, not a runtime dependency or a post-commit regeneration command.

Scripts with absolute workspace paths document how the experiments were run.
Portable build/test entry points are in the repository README,
`tests/benchmark_protocol.py`, `tests/stdio_regression.py` and the CMake tests.
NumPy is needed only by the external protocol benchmark oracle. Archived
native/compiler outputs are not required for the Docker source build.

The production executable, core tests, parser tests, query regression and
resource test are built from source by Docker. No generated executable, cached
query answer or local secret is part of this archive. Full raw logs may repeat
SQL/result data intentionally; the material's `selection` fields explain the
smaller embedded representation.
