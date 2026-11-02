#!/usr/bin/env python3
"""Exhaustively compare the real Unicode predicates with a parent revision.

The extracted production functions are compiled unchanged. Only the common
charset decoder dependency is replaced by a UTF-8 decoder for the old source's
constant Chinese-numeral literals; no classification predicate is mocked.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument('--reference-ref', default='d180fa16b82a609fa3c1142b6376faf354c48f7c')
    parser.add_argument('--cxx', default='c++')
    parser.add_argument('--sanitize', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    base = 'src/storage/fts/utils/unicode_utils'
    sources = {}
    for name in ['h', 'cpp']:
        rel = base + '.' + name
        sources['old_' + name] = subprocess.check_output(
            ['git', 'show', args.reference_ref + ':' + rel], cwd=args.repo).decode()
        sources['new_' + name] = (args.repo / rel).read_text()
    names = re.findall(r'static bool (\w+)\(', sources['old_h'])
    assert len(names) == 13, names
    prelude = r'''
#include <cstddef>
#include <cstdint>
#include <cstdio>
using ob_wc_t = unsigned long;
#define ARRAYSIZEOF(x) (sizeof(x) / sizeof((x)[0]))
namespace common {
enum Charset { CHARSET_UTF8MB4 };
template <Charset> int ob_charset_decode_unicode(
    const unsigned char *start, const unsigned char *end, ob_wc_t &value)
{
  if (start == end) return -1;
  unsigned char byte = *start;
  int width = byte < 0x80 ? 1 : (byte < 0xe0 ? 2 : (byte < 0xf0 ? 3 : 4));
  if (end - start < width) return -1;
  value = byte & (width == 1 ? 0x7f : (0x7f >> width));
  for (int i = 1; i < width; ++i) {
    if ((start[i] & 0xc0) != 0x80) return -1;
    value = (value << 6) | (start[i] & 0x3f);
  }
  return width;
}
}
'''
    def strip(text):
        return re.sub(r'^\s*#\s*(?:include|ifndef|define _OCEANBASE|endif).*$', '', text, flags=re.M)
    code = prelude
    for version in ['old', 'new']:
        code += '\nnamespace ' + version + '_version {\n'
        code += strip(sources[version + '_h']) + '\n' + strip(sources[version + '_cpp']) + '\n}\n'
    code += '\nint main() {\n  unsigned long long checks = 0;\n'
    code += '  const uint32_t extra[] = {0x110000, 0x1fffff, 0x7fffffff, 0xffffffff};\n'
    code += '  for (uint32_t index = 0; index < 0x110004; ++index) {\n'
    code += '    uint32_t cp = index < 0x110000 ? index : extra[index - 0x110000];\n'
    for name in names:
        code += f'''    if (old_version::oceanbase::storage::ObUnicodeBlockUtils::{name}(cp)
        != new_version::oceanbase::storage::ObUnicodeBlockUtils::{name}(cp)) {{
      std::fprintf(stderr, "{name}: U+%08X differs\\n", cp); return 1;
    }}
    ++checks;
'''
    code += '  }\n  std::printf("PASS %llu predicate comparisons\\n", checks);\n}\n'
    with tempfile.TemporaryDirectory(prefix='fts-unicode-predicates-') as directory:
        path = Path(directory)
        (path / 'test.cpp').write_text(code)
        flags = ['-std=c++17', '-O2', '-Wall', '-Wextra']
        if args.sanitize:
            flags += ['-fsanitize=address,undefined', '-fno-omit-frame-pointer']
        subprocess.run([args.cxx, *flags, str(path / 'test.cpp'), '-o', str(path / 'test')], check=True)
        result = subprocess.check_output([str(path / 'test')], text=True)
    output = {'reference_ref': args.reference_ref, 'sanitized': args.sanitize,
              'functions': names, 'codepoints': 0x110004, 'comparisons': 0x110004 * len(names),
              'result': result.strip(), 'sources_sha256': {
                  name: hashlib.sha256(text.encode()).hexdigest() for name, text in sources.items()}}
    args.output.write_text(json.dumps(output, indent=2) + '\n')
    print(result.strip())


if __name__ == '__main__':
    main()
