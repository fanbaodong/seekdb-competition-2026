#!/usr/bin/env python3
"""Differential test of the actual extracted fixed-presence merge template.

This is a focused algorithm/ownership harness, NOT an actual storage, SQL or
performance test. The complete template and binary comparator are extracted
verbatim from the candidate source and a specified Git reference/source root.
Only surrounding datum/child/evaluation interfaces are minimal test doubles.
The same cases also check an independent sorted-set union oracle. Child buffers
are poisoned on refill; refilling after borrowing an output ID is forbidden.

Example (from repo root):
  python3 unittest/storage/fts/test_presence_merge_kernel.py \
    --reference-ref 16be02581d3976a7c4874b4244407e3eac44bea7 \
    --cxx clang++ --sanitize --output /tmp/presence-kernel-report.json
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

KERNEL = 'src/storage/retrieval/ob_text_daat_iter.cpp'
HELPER = 'src/storage/retrieval/ob_sparse_retrieval_util.h'


def extract(text, start, end):
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError('source boundaries changed; update test extractor')
    return text[text.index(start):text.index(end)].rstrip() + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = Path(__file__).resolve().parents[3]
    parser.add_argument('--repo', type=Path, default=source)
    ref = parser.add_mutually_exclusive_group(required=True)
    ref.add_argument('--reference-ref')
    ref.add_argument('--reference-source', type=Path)
    parser.add_argument('--cxx', default=os.environ.get('CXX', 'c++'))
    parser.add_argument('--sanitize', action='store_true')
    parser.add_argument('--emit-only', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    functions = {}
    hashes = {}
    for which in ('reference', 'candidate'):
        def read(rel):
            if which == 'candidate':
                return (args.repo / rel).read_text(encoding='utf-8')
            if args.reference_source:
                return (args.reference_source / rel).read_text(encoding='utf-8')
            return subprocess.check_output(['git', '-C', str(args.repo), 'show',
                args.reference_ref + ':' + rel]).decode('utf-8')
        kernel = extract(read(KERNEL), 'template <int64_t DIMS>\nint ObTextDaaTIter::get_fixed_presence_union_rows',
                         'int ObTextDaaTIter::get_presence_union_rows')
        helper = extract(read(HELPER), 'OB_INLINE int compare_binary_retrieval_id',
                         'inline common::ObDatumCmpFuncType retrieval_id_cmp')
        functions[which] = helper + '\n' + kernel
        hashes[which] = {name: hashlib.sha256(value.encode()).hexdigest()
                         for name, value in [('kernel', kernel), ('comparator', helper)]}
    fixture = Path(__file__).with_name('presence_merge_kernel_fixture.cpp.in').read_text(encoding='utf-8')
    declaration = fixture.split('// BEGIN_ITERATOR_DECL\n', 1)[1].split('// END_ITERATOR_DECL', 1)[0]
    fixture = fixture[:fixture.index('// BEGIN_ITERATOR_DECL')] + fixture.split('// END_ITERATOR_DECL\n', 1)[1]
    for which in functions:
        marker = '// EXTRACTED_' + which.upper()
        fixture = fixture.replace(marker, 'namespace ' + which + ' {\n' + declaration + functions[which] + '}\n')
    if args.emit_only:
        args.emit_only.write_text(fixture, encoding='utf-8')
        print(json.dumps({'emitted': str(args.emit_only), 'source_sha256': hashes}, indent=2))
        return
    compiler = shutil.which(args.cxx)
    if not compiler:
        raise SystemExit('C++ compiler unavailable: ' + args.cxx)
    with tempfile.TemporaryDirectory(prefix='fts-presence-kernel-') as temp:
        cpp, exe = Path(temp) / 'kernel.cpp', Path(temp) / ('kernel.exe' if os.name == 'nt' else 'kernel')
        cpp.write_text(fixture, encoding='utf-8')
        command = [compiler, '-std=c++17', '-O1', '-g', '-Wall', '-Wextra', '-Werror', str(cpp), '-o', str(exe)]
        if args.sanitize:
            command += ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
        build = subprocess.run(command, text=True, capture_output=True)
        if build.returncode:
            raise SystemExit(build.stdout + build.stderr)
        run = subprocess.run([str(exe)], text=True, capture_output=True)
        report = {'source_sha256': hashes, 'reference_ref': args.reference_ref,
                  'reference_source': str(args.reference_source) if args.reference_source else None,
                  'compiler': subprocess.check_output([compiler, '--version'], text=True).splitlines()[0],
                  'sanitizers': args.sanitize, 'exit_code': run.returncode,
                  'stdout': run.stdout, 'stderr': run.stderr}
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, indent=2))
        if run.returncode:
            raise SystemExit(run.returncode)


if __name__ == '__main__':
    main()
