#!/usr/bin/env python3
"""Exercise the actual stable prefix distribution block against a full-key oracle.

This supplements SQL/index regressions, which exercise real collation key
generation. The extracted block is compiled unchanged, including cancellation
and tail-comparison error handling. Requires a C++17 compiler.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--compiler', default='c++')
    ap.add_argument('--cxxflag', action='append', default=[])
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    repo = Path(__file__).resolve().parents[3]
    source = repo / 'src/sql/engine/sort/ob_sort_op_impl.cpp'
    text = source.read_text(encoding='utf-8')
    start = text.index('  if (eligible) {\n    // Stable byte distribution')
    end = text.index('  allocator.free(storage);', start)
    block = text[start:end]
    fixture = Path(__file__).with_name('stable_sort_prefix_fixture.cpp.in').read_text(encoding='utf-8')
    assert fixture.count('/* PRODUCTION_SORT_BLOCK */') == 1
    args.output.mkdir(parents=True, exist_ok=True)
    generated = args.output / 'stable_sort_prefix.cpp'
    generated.write_text(fixture.replace('/* PRODUCTION_SORT_BLOCK */', block), encoding='utf-8')
    results = {}
    for mode, flags in [('normal', ['-O2']),
                        ('sanitized', ['-O1', '-g', '-fsanitize=address,undefined', '-fno-omit-frame-pointer'])]:
        binary = args.output / mode
        subprocess.run([args.compiler, '-std=c++17', *args.cxxflag, *flags, str(generated), '-o', str(binary)], check=True)
        run = subprocess.run([str(binary)], check=True, text=True, capture_output=True)
        (args.output / f'{mode}.txt').write_text(run.stdout + run.stderr, encoding='utf-8')
        results[mode] = run.stdout.strip()
    manifest = {'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                'extracted_block_sha256': hashlib.sha256(block.encode()).hexdigest(),
                'generated_fixture_sha256': hashlib.sha256(generated.read_bytes()).hexdigest(),
                'results': results}
    (args.output / 'result.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
