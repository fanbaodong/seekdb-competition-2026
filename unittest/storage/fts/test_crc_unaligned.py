#!/usr/bin/env python3
"""Compile the actual CRC implementation and compare it with the original.

Example (Linux x86-64 with an SSE4.2-capable CPU):
  python3 unittest/storage/fts/test_crc_unaligned.py \
      --cxx clang++ --linker lld --sanitizers --output-dir /tmp/seekdb-crc-test

The current source is read without modification. The reference function comes
from an immutable Git revision, not from a rewritten model of the old function.
The C++ driver additionally checks an independent byte-wise Castagnoli oracle.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


SOURCE = 'src/oblib/lib/checksum/ob_crc64.cpp'
REFERENCE = '16be02581d3976a7c4874b4244407e3eac44bea7'
SIGNATURE = 'uint64_t crc64_sse42(uint64_t uCRC64, const char* buf, int64_t len)'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def extract(data, function_name):
    source = data.decode('utf-8').replace('\r\n', '\n')
    begin = source.index(SIGNATURE)
    end = source.index('\nuint64_t crc64_sse42_manually', begin)
    macros = source.rfind('#if defined(__GNUC__) && defined(__x86_64__)', 0, begin)
    if macros < 0:
        raise ValueError('CRC architecture macros not found')
    function = source[begin:end]
    function = function.replace('uint64_t crc64_sse42(', f'uint64_t {function_name}(', 1)
    # Extract the complete architecture preamble and complete real function.
    # Only rename its external symbol so both implementations can be linked.
    return '#include <cstdint>\n#include <cstddef>\n' + source[macros:begin] + function


def run(command, output):
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output.write_text(result.stdout, encoding='utf-8')
    if result.returncode:
        raise RuntimeError(f'Command failed (exit={result.returncode}); see {output.name}')
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cxx', default=os.environ.get('CXX', 'c++'))
    parser.add_argument('--linker', help='Optional compiler linker selector, e.g. lld')
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--reference', default=REFERENCE)
    parser.add_argument('--sanitizers', action='store_true')
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[3]
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    candidate = (repo / SOURCE).read_bytes()
    reference = subprocess.check_output(['git', '-C', str(repo), 'show', f'{args.reference}:{SOURCE}'])
    revision = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', args.reference], text=True).strip()
    originals = out / 'original-function.cpp'
    candidates = out / 'candidate-function.cpp'
    originals.write_text(extract(reference, 'original_crc'), encoding='utf-8')
    candidates.write_text(extract(candidate, 'candidate_crc'), encoding='utf-8')
    driver = Path(__file__).with_suffix('.cpp')
    manifest = {
        'source': SOURCE,
        'reference_commit': revision,
        'reference_sha256': digest(reference.replace(b'\r\n', b'\n')),
        'candidate_sha256': digest(candidate.replace(b'\r\n', b'\n')),
        'original_extracted_sha256': digest(originals.read_bytes()),
        'candidate_extracted_sha256': digest(candidates.read_bytes()),
        'driver_sha256': digest(driver.read_bytes().replace(b'\r\n', b'\n')),
        'runs': [],
    }
    (out/'source-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    run([args.cxx, '--version'], out/'toolchain.txt')
    variants = [('normal', ['-O2'])]
    if args.sanitizers:
        variants.append(('sanitized', ['-O1', '-g', '-fsanitize=address,undefined', '-fno-omit-frame-pointer']))
    for label, flags in variants:
        binary = out / f'test-crc-{label}'
        command = [args.cxx, '-std=c++17', '-Wall', '-Wextra', '-Werror']
        if args.linker:
            command.append(f'-fuse-ld={args.linker}')
        command += flags + [str(originals), str(candidates), str(driver), '-o', str(binary)]
        (out/f'{label}-command.json').write_text(json.dumps(command, indent=2), encoding='utf-8')
        run(command, out/f'{label}-build.log')
        result = run([str(binary)], out/f'{label}-result.txt')
        manifest['runs'].append({'variant': label, 'binary_sha256': digest(binary.read_bytes()), 'result': result.strip()})
        (out/'source-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        print(label + ': ' + result.strip(), flush=True)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
