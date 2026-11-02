/*
 * Copyright (c) 2025 OceanBase.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

#include "src/storage/fts/utils/unicode_utils.h"


namespace oceanbase
{
namespace storage
{
// See: java's Character.UnicodeBlock

bool ObUnicodeBlockUtils::is_unicode_cn_number(ob_wc_t unicode)
{
  switch (unicode) {
    case 0x4E00: // 一
    case 0x4E8C: // 二
    case 0x4E24: // 两
    case 0x4E09: // 三
    case 0x56DB: // 四
    case 0x4E94: // 五
    case 0x516D: // 六
    case 0x4E03: // 七
    case 0x516B: // 八
    case 0x4E5D: // 九
    case 0x5341: // 十
    case 0x96F6: // 零
    case 0x58F9: // 壹
    case 0x8D30: // 贰
    case 0x53C1: // 叁
    case 0x8086: // 肆
    case 0x4F0D: // 伍
    case 0x9646: // 陆
    case 0x67D2: // 柒
    case 0x634C: // 捌
    case 0x7396: // 玖
    case 0x62FE: // 拾
    case 0x767E: // 百
    case 0x5343: // 千
    case 0x4E07: // 万
    case 0x4EBF: // 亿
    case 0x4F70: // 佰
    case 0x4EDF: // 仟
    case 0x842C: // 萬
    case 0x5104: // 億
    case 0x5146: // 兆
    case 0x5345: // 卅
    case 0x5EFF: // 廿
      return true;
    default:
      return false;
  }
}

} //  namespace storage
} //  namespace oceanbase
