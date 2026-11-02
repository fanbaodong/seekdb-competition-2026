#!/usr/bin/env python3
"""Fault-inject the actual checksum-report function against its Git reference.

SQL, metadata and sleep are test doubles; the retry/error function is extracted
verbatim apart from its qualified name. This does not replace real DDL tests.
Requires Git and a C++17 compiler with ASan/UBSan.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess


def extract(source, name):
    first = 'int oceanbase::storage::ObDDLStorageUtil::report_ddl_sstable_checksum('
    end = '\nint oceanbase::storage::ObDDLStorageUtil::init_macro_block_writer('
    body = source[source.index(first):source.index(end)].strip()
    return body.replace(first, f'int {name}(', 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--reference', default='8a78f67e41893f349a8bd32e76b4e635f061baea')
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--cxx', default=os.environ.get('CXX', 'c++'))
    args = ap.parse_args()
    repo = Path(__file__).resolve().parents[3]
    rel = 'src/storage/ddl/ob_ddl_common_storage_impl.cpp'
    reference = subprocess.check_output(['git', '-C', str(repo), 'show', args.reference + ':' + rel]).decode()
    candidate = (repo / rel).read_text(encoding='utf-8')
    bodies = [extract(reference, 'reference_report'), extract(candidate, 'candidate_report')]
    harness = r'''
#include <cassert>
#include <cstdint>
#include <iostream>
#define OB_SUCCESS 0
#define OB_INVALID_ARGUMENT -4002
#define OB_INVALID_ID UINT64_MAX
#define OB_UNLIKELY(x) (x)
#define OB_FAIL(x) (0 != (ret = (x)))
struct State { int calls=0, fail_count=0, error=-4006, meta_error=0, meta_calls=0; int64_t slept=0; } state;
struct ObTabletID { bool valid=true; bool is_valid() const {return valid;} };
struct ObTabletHandle { bool valid=true; bool is_valid() const {return valid;} };
int64_t checksums[] = {42, -7, INT64_MAX, 0};
struct Meta { const int64_t *get_col_checksum() const {return checksums;} int64_t get_col_checksum_cnt() const {return 4;} } meta;
struct ObSSTableMetaHandle { Meta &get_sstable_meta() {return meta;} };
struct ObSSTable { int get_meta(ObSSTableMetaHandle &) {++state.meta_calls; return state.meta_error;} };
struct ObTabletDDLUtil {
 static int report_ddl_checksum(const ObTabletID &tablet, uint64_t table, int64_t execution,
                               int64_t task, const int64_t *values, int64_t count, uint64_t format) {
   assert(tablet.valid && table==123 && execution==17 && task==19 && format==23);
   assert(values==checksums && count==4 && values[0]==42 && values[1]==-7 && values[2]==INT64_MAX);
   ++state.calls;
   return state.calls <= state.fail_count ? state.error : 0;
 }
};
void ob_usleep(int64_t micros) {state.slept+=micros;}
'''
    harness += '\n'.join(bodies)
    harness += r'''
int main() {
  int cases=0;
  for (int fail=0; fail<=11; ++fail) for (int error : {-4006,-4012,-4023}) {
    State results[2]; int codes[2];
    for (int version=0;version<2;++version) {
      state=State{}; state.fail_count=fail; state.error=error;
      ObTabletID id; ObTabletHandle h; ObSSTable table;
      auto fn=version==0?reference_report:candidate_report;
      codes[version]=fn(id,123,17,19,23,h,&table);
      results[version]=state;
    }
    const bool success=fail<10;
    assert(codes[0]==codes[1] && codes[1]==(success?0:error));
    assert(results[0].calls==results[1].calls && results[1].calls==(success?fail+1:10));
    assert(results[0].meta_calls==1 && results[1].meta_calls==1);
    assert(results[0].slept==100000 && results[1].slept==(success?0:100000));
    ++cases;
  }
  for (int invalid=0;invalid<8;++invalid) for (int version=0;version<2;++version) {
    state=State{}; ObTabletID id; ObTabletHandle h; ObSSTable table;
    uint64_t target=123; int64_t execution=17,task=19,format=23; ObSSTable *p=&table;
    switch(invalid) {
      case 0:id.valid=false;break; case 1:target=OB_INVALID_ID;break;
      case 2:execution=-1;break; case 3:task=-1;break; case 4:format=-1;break;
      case 5:h.valid=false;break; case 6:p=nullptr;break; case 7:state.meta_error=-4023;break;
    }
    auto fn=version==0?reference_report:candidate_report;
    assert(fn(id,target,execution,task,format,h,p)==(invalid==7?-4023:OB_INVALID_ARGUMENT));
    assert(state.calls==0 && state.slept==0 && state.meta_calls==(invalid==7?1:0));
    ++cases;
  }
  std::cout << "PASS " << cases << " retry and metadata cases\n";
}
'''
    args.output.mkdir(parents=True, exist_ok=True)
    cpp = args.output / 'checksum.cpp'
    cpp.write_text(harness, encoding='utf-8')
    result = {'reference': args.reference, 'source': rel,
              'candidate_function_sha256': hashlib.sha256(bodies[1].encode()).hexdigest()}
    for mode, flags in [('normal', ['-O2']), ('sanitized', ['-O1', '-g', '-fsanitize=address,undefined', '-fno-omit-frame-pointer'])]:
        binary = args.output / mode
        subprocess.run([args.cxx, '-std=c++17', *flags, str(cpp), '-o', str(binary)], check=True)
        output = subprocess.check_output([str(binary)], text=True)
        (args.output / (mode + '.txt')).write_text(output)
        result[mode] = output.strip()
    (args.output / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
