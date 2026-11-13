# Agent material input investigation, 2026-11-13

The participant reports that commit `c4936141c7c308bfd8f82f4bcee22e3762e6dc5d`
passed the MySQL gate and received performance E=3817.384752. Its Agent result
was invalid/null. The displayed message combines pending review, an out-of-range
score and a missing material digest. The organizer has not supplied a grader
report, exact failure category or locked-material receipt. No specific backend
failure has therefore been established.

The supplied contest rules specify unbounded raw Agent scores and three reviews,
with review required for certain disagreements or insufficient evidence. They
also distinguish invalid input from a grader/output-service failure. The generic
UI mention of 0–100 conflicts with the unbounded description, but does not prove
which validator ran. More questions or text cannot guarantee validity or a rank.

## Confirmed local input properties and compatibility risk

The previous material was valid UTF-8 JSON with an object root, below the stated
128 KiB raw-file cap, and had identical root/agent copies. Its raw size was
129,911 bytes. However, a normal UTF-8 pretty serialization was 134,199 bytes;
an ASCII-escaped serialization was 172,116 bytes. It also had a 129,910-byte
physical line. An intermediary that reserializes or limits lines could encounter
a size problem. This is a compatibility hypothesis, not a confirmed platform
behavior or root cause.

`agent/package_material.py` now reproducibly packages the immutable c493 source:

- All 45 conversation contents, including all 15 actual participant messages,
  remain unchanged. No participant answer or interaction was generated.
- All 21 historical experiments remain. Repeated metadata and duplicate output
  are reduced; essential results and contrasts are embedded as string fields.
  The scope explicitly describes these selections and historical test dates.
- The current file is 78,283 bytes. Six UTF-8/ASCII and indentation combinations
  range from 75,797 to 119,571 bytes. The longest line is 3,533 bytes.
- Both copies have SHA-256
  `b27aa8b0cc5281e9e7a41ec8284883321ecc5e4ce3e299f1d96be5c59d406ad1`.
- Strict Python parsing rejects duplicate keys and nonstandard constants;
  independent Node parsing and fatal UTF-8 decoding also pass. Ten existing
  exact excerpt pointers still resolve to strings and match their contents.

Reproduce the local checks with `python3 tests/check_material.py`. The packaging
manifest is [material-validation.json](artifacts/release-20261113/material-validation.json).
These checks validate the submitted input, not an unknown grader's generated
report, citation choices, review state or platform-locked digest. Repository
checksum files are not substitutes for the platform's own receipt.

## Submission boundary

The material remains a real historical learning record. The November 13
profiling, optimization choices and tests are Agent work, performed independently
of the learning answers; they are documented separately and not attributed to
the participant. Source, Dockerfile, both identical material copies and the
checksum are to be included in one release commit. No formal platform attempt
was used during this investigation. The organizer's report remains necessary
to determine the actual prior failure or resolve a recurring backend failure.
