# seekdb 全文索引性能优化：第十三轮

本轮最终选择 **CANDIDATE4**。两组完整 ABBA、共 8 次运行中，相对上一版 round12 的本地分组等权耗时改善为 **+10.465%**。这是本地对照结果，**新版平台得分尚待评测，不代表已经满分**。

生成时间：2026-11-02 03:50:07 UTC。

## 版本与结果边界

| 项目 | 内容 |
| --- | --- |
| 对照版本 | `16be02581d3976a7c4874b4244407e3eac44bea7` |
| 对照分支 | `competition/12-fts-round12` |
| 用户提供的旧版平台结果 | **44.736 / 50**，2026-11-01 23:33 Asia/Shanghai |
| 本轮分支 | `competition/12-fts-round13` |
| 本轮 Commit id | 以包含本报告的 Git 提交为准；推送后完整 SHA 记录于题目目录的“提测版本.md” |
| 最终候选二进制 SHA-256 | `de630290964e1fa6c08ffb76a6b3ebad9c6be25c1169ef7e16100c2e072c5b69` |
| 本轮平台分数 | 待提交并完成评测 |

44.736 分对应 round12，不是本轮新代码。此处所有本地改善均以 round12 为参照，赛事评分使用的官方基准与之不同；不能把本地百分比加到旧分数，也不能据此直接换算新分数。平台的 `git_dirty=1` 是原始报告字段，单凭它不能诊断性能或提交有效性。

## 最终修改

1. **存在性检索合并循环（C1）**：在 `src/storage/retrieval/ob_text_daat_iter.cpp`，按两路/三路、UInt64/8 字节/16 字节文档 ID 和 LIMIT 状态分离稳定的热循环。混合宽度与扩展值回到通用比较；保留重复 ID 合并、输入耗尽、错误和生命周期处理，评分路径不借此跳过语义。
2. **短输入 CRC 与 DAT 内联（C2）**：在 `src/oblib/lib/checksum/ob_crc64.cpp` 降低短、未对齐输入开销；将 DAT `match_with_hit` 原有实现内联，减少字符级调用边界。以回归结果约束返回值，不改分词规则。
3. **单字符词典查找上下文（C3）**：在 IK CJK 处理当前输入字符时创建栈上、最多 4 项的 `DictionaryCharLookup`。按 DAT identity 分离字符编码和 NOT_FOUND；多活动前缀可复用同一字符的查询。容量满、输入视图不同、空输入或不适用时回到原查找；其他错误不缓存。没有共享可变状态，也不跨字符、文档或 SQL 请求缓存 token / 查询结果。
4. **批量排序预扫描缓冲（C4）**：在 `src/sql/engine/sort/ob_sort_op.cpp` 的 `scan_all_then_sort_batch` 中，将 staging 阈值由 16 KiB 调整为 2 MiB，与已有标量预扫描预算一致，减少过早 spill 造成的压缩和回读。保留外排、执行顺序、PX 进度和错误传播。**2 MiB 是 staging 阈值，不是严格的总内存或 RSS 上限。**

最终共有 12 个实现文件变化。Windows 与实际编译环境分别核验 6670 个源文件，未见不一致；24 个 overlay 路径（含显式恢复到基线的路径）已有核验记录。`windows-source-verification.json` 确认 benchmark、CI 和构建配置未修改；没有修改测试数据、正式 SQL、计时器或计分公式。

## 正式本地对照

每组顺序均为 baseline / candidate / candidate / baseline，执行完整 fresh load。固定参数：ROWS=20000、BATCH=500、ROUNDS=3000、QUERY_ROUNDS=200、SAMPLES=3、WARMUP=30、SKIP_LOAD=0。原始脚本与输入不变；每次报告的均值等权聚合，保留全部慢样本，不删异常、不减 SELECT 1 延迟、不用中位数替代评分均值。

| 指标 | round12 均值 | CANDIDATE4 均值 | 耗时改善 `1 - new/old` |
| --- | ---: | ---: | ---: |
| `build_beng_en_sec` | 2.448000 s | 2.105750 s | +13.981% |
| `build_ik_all_sec` | 5.735000 s | 5.141500 s | +10.349% |
| `build_ik_content_sec` | 3.924750 s | 3.611750 s | +7.975% |
| `tokenize_beng_avg_ms` | 0.112625 ms | 0.110600 ms | +1.798% |
| `tokenize_ik_avg_ms` | 0.175950 ms | 0.139075 ms | +20.958% |
| `query_beng_avg_ms` | 0.583450 ms | 0.530500 ms | +9.075% |
| `query_cn_avg_ms` | 0.474150 ms | 0.419275 ms | +11.573% |
| `query_mixed_avg_ms` | 0.499025 ms | 0.444625 ms | +10.901% |
| `query_limit_avg_ms` | 0.246375 ms | 0.232950 ms | +5.449% |

| 分组 | 等权改善 |
| --- | ---: |
| 建索引（三项） | +10.768% |
| 分词（两项） | +11.378% |
| 查询（四项） | +9.250% |
| 三组等权平均 | **+10.465%** |

完整均值、范围、逐次结果和配对值见 `round13-candidate4-fresh1-combined-comparison.json`。九项均值均改善，但这不是置信区间或平台成绩保证。SELECT 1 从 0.094200 ms 变为 0.102150 ms，**本身变慢 8.439%**；其漂移原样披露，未进行扣除或校正。运行环境与赛事环境不同，调度和构建耗时仍有波动。

## 候选历史与不利结果

| 候选 | 测量性质与结果 | 决策限制 |
| --- | --- | --- |
| C1 | SKIP_LOAD=1 的查询诊断；CN/BENG/mixed 约改善 8.72%/4.88%/8.61%，LIMIT 约退化 5.71% | 不是完整计分实验，只用于检查查询方向 |
| C2 | 完整 ABBA 综合 -18.894%；查询组 -57.691% | 存在整组异常及已知并行干扰，保留全部记录，不能宣称该组总体提速 |
| C3 | 完整 ABBA 综合 +1.354%；build -9.035%、tokenize +4.556%、query +8.541% | 本地仅 +1.354%，不能把分词收益当作全局收益 |
| C4 | 两组共 8 次完整 ABBA，综合 +10.465% | 最终选择；官方新分数仍待评测 |

C2 的 new2 CN 查询报告均值 2.8729 ms、标准差 3.4186 ms，其中一次样本 7.7075 ms，另两次约 0.4393/0.4719 ms。已知同期曾执行轻量上下文单元编译/测试和词典输入生成：保守时间窗 10:50:08–10:52:09，另一次输入生成结束于 10:55:37（Asia/Shanghai）。这构成测量干扰风险，但没有证据证明它就是慢样本的唯一原因。C2 全组和失败记录均保留；最终 C4 另做独立测量，计时期间停止其他 agent 的测试/编译负载。

## 正确性与实现路径验证

最终 `candidate4-correctness-audit.json` 独立比对确认：

- 18 组 SQL 回归、515 条语句；24 组原生 mysqltest 通过。
- 精确结果回归 18 组、27851 行；BMW 88 个查询、155947 行，保留 4 个原本预期的错误；评分/排序输出与参考相同。
- 8 会话并发 3120 次精确比较；普通和扩展词典分词合计 7920 个结果相同。
- 新增单字符上下文回归 56 个串行结果与 1792 次并发查询相同，含真实多活动前缀、同字符跨 range、不同编码、NULL 与异常输入。生产头文件 ASan/UBSan 回归覆盖 8 线程、16000 个独立上下文。
- C3 已完成实际词典 275908 词条、17246 个精确输出对照；C4 沿用未变的词典实现，未将它表述为 C4 重跑一次全目录。
- 排序边界 52 项、377727 行；双 DDL 并发回归在每表 16384 行条件下检查 48 个有序结果 hash。
- 存在性合并的实际函数提取测试覆盖 3906 用例、扩展比较器、借用结果内存与 refill poison，ASan/UBSan 通过。SQL 中显式主键宽度不等于内部 doc ID 宽度，该层边界由直接内核测试补足。

C4 的独立 perf 采样确认真正调用 `scan_all_then_sort_batch`（inclusive 11.01%）；仍观察到 spill。双 DDL JSON 的 `prescan_observed` 仍为 null，覆盖证据来自单独的 perf 记录，不把该字段改成 true。一次诊断 VmHWM 为 baseline 900104 KiB、C4 833868 KiB；**单次值不支持内存节省结论**，也不代表严格内存上限。

## 测试工具修正与原失败记录

新增上下文 driver 首次在 corpus metadata 比较处误报：Python tuple 经 JSON 变为 list，整数字典键经 JSON 变为字符串。修正仅把比较对象经过 JSON round-trip 规范化，未改变 SQL 预期结果。`candidate3-initial-json-comparison.json` 证明首次 baseline/candidate 完整 JSON 的 schema、corpus、serial、concurrent_queries 四部分当时已经全部相同。原始 `candidate3-char-context-initial.*` 与 `candidate3-full-pipeline-initial.log` 保留。

早期新 mysqltest 的 CREATE TABLE 回显缩进也曾造成文本差异，已修正回显基线格式；原 reject/log 保留。上述工具修正与真实性能失败分开记录，不删除失败历史以制造全绿。

## 可复核证据与交付

本地原始证据位于题目文件夹的 `validation-round13/`。本报告脚本只读取已有证据并写 Markdown/清单，不编译、不启动数据库、不运行测试、不提交代码。脚本参数绑定最终 candidate 和 measurement prefixes；缺失或不匹配的数据会直接报错。

已随提交保存文本证据于 `results/`，原始 SHA-256 见 `evidence-sha256.json`。证据选择说明见 `results/report-evidence-recommendations.json`：

1. `platform-round12.json`，C1/C2/C3 与最终完整 comparison JSON；C4 两组全部 raw/parsed benchmark 报告，C2 异常组原样保留。
2. `candidate4-correctness-audit.json`、`final-source-verification.json`、`windows-source-verification.json`，各候选 binary SHA-256（二进制只保存 hash，不提交可执行文件）。
3. 构建/回归完成记录、并发与新边界测试记录、C3 初次 metadata 误报和修正前后的比对，以及独立预扫描 perf/内存诊断。
4. 大体积全量结果 JSON 原件继续留本地，以审计内记录的 SHA-256 绑定；需要复核时可按原件提供。发布副本如需去掉用户名、绝对主目录、凭据或带签名 URL，必须标为 sanitized copy，并保留原件及原件 hash。

不建议把数据库目录、大二进制、编译产物、压缩恢复包、perf.data 或任何 token 加入代码提交。测量记录不包含可推导的满分承诺；最终 Branch / Commit id 以完成 push 后的远端核验为准。

## 最终归档

本地全量原始证据归档 `validation-round13-evidence.tar.gz` 共 651 个经 SHA-256 复核的成员，压缩后 9635955 字节；归档 SHA-256 为 `e5038ed498ef18cd9d69f679ca15db90f1705d04d128b71b37f860de4e539795`。归档保留在题目目录，仓库仅包含选取的文本证据。

CRC 测试从真实生产函数提取，GCC 与实际编译器 Clang 17 各运行普通及 ASan/UBSan 版本，每版 1,632,454 个用例；与旧实现及独立 Castagnoli 逐字节参考实现一致，覆盖边界保护页、未对齐输入、种子高位和分块续算。
