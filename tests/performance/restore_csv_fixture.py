#!/usr/bin/env python3
"""Verify the published fixture hashes and optionally restore CSV record CRLFs.

Git's text normalization removes CSV record CRLFs while preserving the embedded
LFs in quoted fields. Recovery is permitted only when parsing/re-serializing the
same records produces exactly the SHA-256 already published in manifest.json.
Neither the manifest nor any oracle, query, or benchmark setting is changed.
"""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path


def verify(directory, apply=False):
    root = directory.resolve(strict=True)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    pending = []
    for name, expected in manifest["files"].items():
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError(f"fixture path escapes its directory: {name}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == expected:
            continue
        if path.suffix != ".csv":
            raise ValueError(f"non-CSV checksum mismatch: {name}")
        output = io.StringIO(newline="")
        csv.writer(output, lineterminator="\r\n").writerows(
            csv.reader(io.StringIO(data.decode("utf-8"), newline="")))
        restored = output.getvalue().encode("utf-8")
        if hashlib.sha256(restored).hexdigest() != expected:
            raise ValueError(f"CSV mismatch is not a recoverable record-line-ending change: {name}")
        pending.append((name, path, restored))
    # Validate every candidate before writing any file.
    if apply:
        for _, path, restored in pending:
            path.write_bytes(restored)
    return dict(files_verified=len(manifest["files"]),
                recoverable_csv_files=[name for name, _, _ in pending], applied=apply)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path,
                        default=Path(__file__).parent / "multimodal_search/data")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(verify(args.directory, args.apply), indent=2))
