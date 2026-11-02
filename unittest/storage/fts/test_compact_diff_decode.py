#!/usr/bin/env python3
"""Extract the production short-batch decoder; verify bytes and ownership under ASan/UBSan.

Real SQL regression also covers native encoder selection and general fallback paths.
This focused harness supplies only metadata, datum and allocator test doubles.
"""
from pathlib import Path
import argparse,hashlib,json,subprocess

ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument('--output',type=Path,required=True)
ap.add_argument('--compiler',default='c++')
args=ap.parse_args()
repo=Path(__file__).resolve().parents[3]
source=repo/'src/storage/blocksstable/encoding/ob_string_diff_decoder.cpp'
text=source.read_text(encoding='utf-8')
start=text.index('    const uint16_t string_size = header_->string_size_;')
end=text.index('    } else if (string_size <= min_buf_size && row_cap > 1)',start)
block=text[start:end]+'    }\n    return ret;\n'
fixture=Path(__file__).with_name('compact_diff_decode_fixture.cpp.in').read_text()
assert fixture.count('/* PRODUCTION_BLOCK */')==1
args.output.mkdir(parents=True,exist_ok=True)
cpp=args.output/'decoder.cpp'
cpp.write_text(fixture.replace('/* PRODUCTION_BLOCK */',block),encoding='utf-8')
results={}
for mode,flags in [('normal',['-O2']),('sanitized',['-O1','-g','-fsanitize=address,undefined','-fno-omit-frame-pointer'])]:
    exe=args.output/mode
    subprocess.run([args.compiler,'-std=c++17',*flags,str(cpp),'-o',str(exe)],check=True)
    p=subprocess.run([str(exe)],text=True,capture_output=True,check=True)
    (args.output/(mode+'.txt')).write_text(p.stdout+p.stderr)
    results[mode]=p.stdout.strip()
report=dict(source_sha256=hashlib.sha256(source.read_bytes().replace(b'\r\n',b'\n')).hexdigest(),
            extracted_block_sha256=hashlib.sha256(block.encode()).hexdigest(),results=results)
(args.output/'result.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
