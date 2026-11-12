"""Package authentic participant messages and actual results, without self-scoring."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import statistics
import subprocess

ROOT=Path(__file__).resolve().parent
REPO=ROOT.parent/"repo"
OLD=ROOT.parent/"learning-evidence/fresh-session"
DEST=REPO/"docs/artifacts/learning-20261112"
BASE="053891820923d4b7f015fadbab747625599b09eb"
def sha(raw):return hashlib.sha256(raw).hexdigest()
def read(path):return json.loads(Path(path).read_bytes())
def compact(value):return json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False)
def actual(name):return (ROOT/name).read_text(encoding="utf-8").removesuffix("\n")
def save_json(path,data):Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
def git(*args):return subprocess.check_output(["git",*args],cwd=REPO)

context=read(ROOT/"release-context.json")
assert context["passed"] and context["formal_platform_attempts_used_by_agent"]==0
for path,digest in context["source_sha256"].items():assert sha((REPO/path).read_bytes())==digest,path
assert git("rev-parse","HEAD").decode().strip()==BASE
original=json.loads(git("show",BASE+":agent/conversation.json"))
data=copy.deepcopy(original)
DEST.mkdir(parents=True,exist_ok=True)
for path in ROOT.iterdir():
    if path.is_file() and path.name!="draft-material.json" and path.suffix in (".json",".txt",".py",".cpp"):
        shutil.copyfile(path,DEST/path.name)
draft_copy=DEST/"draft-material.json"
if draft_copy.exists():draft_copy.unlink()
for name in ("official-public-release",):
    shutil.copytree(ROOT/name,DEST/name,dirs_exist_ok=True)
for label,path in (("transaction-initial.json",OLD/"commit-uncertainty/crash-check-result.json"),
                   ("transaction-final.json",ROOT/"crash-release/crash-check-result.json"),
                   ("transaction-harness.py",ROOT/"crash-release/run_crash_checks.py"),
                   ("transaction-plan-before-retest.json",ROOT/"crash-release/participant-plan-before-test.json")):
    shutil.copyfile(path,DEST/label)

data["date"]="2026-11-12"
data["title"]="MiniVectorDB：本人预测、反例、修正和真实复测记录"
data["schema"]="authentic-learning-records-v2"
data["synthetic"]=False
data["scope"]={
 "authorship":"保留重新开始后的真实参与者消息；Agent 负责实现、提问、解释、实验与材料整理。不存在由 Agent 代答并标成参与者真实理解的记录。代码实现的作者仍为 Agent。",
 "organization":"按五个开发问题组织，组内保留问答顺序，不冒充全局逐秒聊天导出。问题组只便于阅读，不指定应计实例数、维度或分数。同一问题的多轮问答、exact/ann、不同维度和重复测量不拆分计分。",
 "completeness":"下列对话包括纳入问题所需的完整参与者原文、Agent 技术纠正、实际结果及限制。实验按 selection 明示选取必要结果；旧 TopK 模型保留全部字段，Docker 检查保留全部前缀真值及实际 exact/ann 响应。完整原始记录另存仓库。输入、预测、实际结果及对比均内嵌，无需外部文件补全。",
 "score_status":"基线 053891820923d4b7f015fadbab747625599b09eb 的平台结果由用户提供：正式准入通过，E=2711.933059，Agent 原始分=1.5。本提交尚未正式提测，不预测新原始分、排名或满分。"}
data["version_context"]={"base_commit":BASE,"official_package_commit":context["official_package_commit"],
 "candidate_image_id":context["image"],"candidate_binary_sha256":context["binary_sha256"],
 "source_sha256":context["source_sha256"],
 "binding":"源码、Dockerfile、材料位于包含本文件的同一次 Git 提交。测试时冻结源文件摘要，提交后逐个 Git 对象核对；镜像 ID 为本地实际测试镜像，不冒充平台锁定回执。",
 "history":"旧 TopK 记录测试旧生产二进制；新增缓存/精度探索使用其各自记录的中间二进制；release-context 与最后回归测试绑定当前最终源码。各阶段结果不混写成同一镜像。"}
data["technical_context"]={
 "query":"普通谓词先于距离计算。候选位置缓存第一次只登记、第二次构建，16 项 LRU、行位置容量总计至多 1 MiB；大型表走原扫描。非 SELECT 操作开始时全部失效，存偏移、不存 mmap 指针或向量副本。",
 "numeric":"AVX2 粗算仅用于保守排除，适用于升序、32–4096 维。准入与排序保持原 double 距离及主键规则；粗算非有限、边界候选、域外维度回落。未启用 fast-math。完整路径保守相对与绝对界由 Agent 分析实现，不能把用户初始的 1e-5 或单独求和 γ_n 直接当最终实现。",
 "durability":"提交标记追加、fdatasync、成功响应的顺序未更改。新缓存不持久化；恢复仍重放完整提交组并截除未提交后缀。",
 "measurement":"核心测试包含自己的输入与真值数据，RSS 不等于数据库 M。JSONL 测试的外部 NumPy 真值不在数据库 cgroup，cgroup 观测包含页缓存和测量助手；本地设备 io.stat 不是官方专用设备 B。"}
data["attribution_and_limits"]=["Agent 给出的数学界、实现代码、测试日志本身，不作为参与者独立理解的替代。参与者的错误和修正均保留。",
 "初始事务回答中的‘我实现’指本项目，不改变 Agent 实现代码的事实。事务复盘原消息以‘这次顺带证’结束，按实际收到的文本保留，未代补结尾。",
 "随机强杀不证明命中某条 fdatasync 指令；未读取短响应不证明管道堵塞；重复恢复后的再次重启不冒充已命中恢复函数内部强杀。",
 "公开用例不能保证隐藏准入，五轮本地测试不能保证官方 E 或 Agent 排名上涨。原始 Agent 分不封顶，40 分来自排名第一，并无可用问答次数换取的固定满分线。"]

# Keep complete model outputs and every observed Docker prefix result.
for experiment in data["experiments"]:
    raw=experiment["output"]
    parsed=json.loads(raw)
    if "scenarios" in parsed:
        selected={k:parsed[k] for k in ("kind","authorship","scope","completed","participant_snapshot_sha256","docker_image_inspect_id","scenarios")}
        experiment["selection"]="All prefixes, full-sort truth and every actual exact/ann response. Redundant Docker lifecycle events omitted; sha256 identifies complete original artifact."
    else:
        selected=parsed
        experiment["selection"]="Complete model output, lossless JSON whitespace compaction; sha256 identifies original artifact."
    experiment["output"]=compact(selected)

conversations=data["conversations"]
message_sources={}
def add(identifier,role,content,kind=None):
    assert identifier not in {x["id"] for x in conversations}
    conversations.append({"id":identifier,"role":role,"record_type":kind or ("verbatim actual participant message" if role=="user" else "Agent technical annotation compiled from actual results; not a participant contribution"),"content":content})
    return len(conversations)-1
def participant(identifier,filename):
    content=actual(filename);message_sources[identifier]=filename;return add(identifier,"user",content)
def result(identifier,path,selected,summary,selection):
    raw=Path(path).read_bytes();artifact=DEST/Path(path).name
    if Path(path).parent!=DEST:
        if not artifact.exists() or artifact.read_bytes()!=raw:shutil.copyfile(path,artifact)
    data["experiments"].append({"id":identifier,"source":"Actual Agent-run tool result","artifact":str(artifact.relative_to(REPO)).replace("\\","/"),"sha256":sha(raw),
       "selection":selection,"summary":summary,"output":compact(selected)})
    return len(data["experiments"])-1

transaction=read(OLD/"next-transaction-question.json")
add("tx-question","assistant",transaction["question"])
add("tx-plan","user",transaction["participant_answer"])
message_sources["tx-plan"]="original next-transaction-question.json participant_answer"
add("tx-first-result","assistant",transaction["agent_result_summary"]+"\n"+"\n".join(transaction["agent_review"]))
add("tx-followup","assistant","先完成上一轮崩溃实验的复盘：同一条 5000 行 INSERT，①显式事务中尚未发送 COMMIT 就被 SIGKILL，②自动提交但客户端未收到成功响应就被 SIGKILL，重启后各允许哪些行数？为什么恢复为 0 行不能证明被杀进程执行了异常处理里的截断代码？请用自己的话回答；我会同时继续性能优化。")
participant("tx-reflection","transaction-reflection.txt")
def crash_excerpt(report):
    selected=[c for c in report["cases"] if c["id"] in ("unread-00","acknowledged","no_request") or c["id"].startswith("large-")]
    unread=[c for c in report["cases"] if c.get("mode")=="unread"]
    return {"binary_context":report["binary_context"],"passed":report["passed"],"summary":report["summary"],
      "case_columns":["id","n","recovered_batch_rows","total_with_sentinel","before_bytes","before_committed_prefix","before_uncommitted_row_frames","before_tail_bytes","after_bytes","after_committed_prefix","retry_response"],
      "cases":[[c["id"],c["n"],c["batch_rows_after_recovery"],c["count_including_confirmed_sentinel"],c["before_recovery"]["file_bytes"],c["before_recovery"]["committed_prefix_bytes"],c["before_recovery"]["uncommitted_complete_row_frames"],c["before_recovery"]["bytes_after_last_commit"],c["after_recovery"]["file_bytes"],c["after_recovery"]["committed_prefix_bytes"],c.get("retry_response")] for c in selected],
      "all_unread_trial_ids":[c["id"] for c in unread],"all_unread_recovered_rows":[c["batch_rows_after_recovery"] for c in unread],
      "all_unread_stdout_bytes_after_kill":[c["kill"]["unread_stdout_bytes_after_kill"] for c in unread],
      "all_tested_retries_correct":all(c.get("retry_final_rows_and_content_correct",True) for c in report["cases"])}
for label in ("initial","final"):
    report=read(DEST/("transaction-"+label+".json"))
    counts=report["summary"]["unread_commit_row_count_set"]
    summary=f"{label}：35 场景通过；30 轮未读取 COMMIT 响应的恢复行数集合为 {counts}（仅允许 0 或 64）；ACK 后 64，未请求 COMMIT 为 0；5000 行显式未提交为 0，自动提交早杀 0、稍后杀 5000。已提交哨兵、字段/float32 位模式、独立帧视图及重复重启一致性均通过。"
    result("transaction-"+label,DEST/("transaction-"+label+".json"),crash_excerpt(report),summary,"All 30 unread outcomes, six representative/control/large cases as an explicitly named column table, physical file/frame counts and aggregate checks; repetitive hashes/delay metadata omitted. Observation limits are in attribution_and_limits.")
    if label=="final":add("tx-retest-result","assistant",summary+" 这次随机强杀的 30 轮均为 64，不要求必须同时观测到 0 和 64；约束是不能出现中间值。原复盘中的 57 帧/32,768 字节属于前次记录，不换写成本次计数。")

add("cache-question","assistant","新的独立问题：我准备缓存“满足普通列等值过滤的行位置”，让重复查询少扫无关记录；向量仍从磁盘映射读取。请预测这种缓存对低匹配比例、高匹配比例和频繁写入三种负载分别有什么收益或代价，并设计一组含 UPDATE、事务内查询、ROLLBACK 的操作来抓出“缓存过期却仍被使用”的错误。请给出你预测的查询结果。")
participant("cache-plan","cache-prediction.txt")
add("cache-initial-feedback","assistant","原 cat BIGINT 与 'a'/'b' 冲突，实际插入返回 TYPE；Agent 明示改为 VARCHAR(1) 后执行，五步结果全符合预测。引擎本来先过滤再读向量，缓存省的是索引遍历、字段定位和谓词求值，不是再次减少匹配行的向量读取。每个缓存项为 id/row/vector 三个 8 字节数，共 24 字节。")
add("cache-followup","assistant","只切换缓存开关、其余代码相同，三轮中位耗时为：1% 匹配重复查询 0.151993→0.007409 秒；99% 匹配重复查询 0.386162→0.333806 秒；每次写后查询 0.046274→0.045647 秒（差异很小）；过滤值不重复 0.143814→0.148876 秒（变慢）。请据此修正成本解释和准入策略：是否仍对 99% 一律禁用，怎样避免一次性条件白建缓存？")
participant("cache-revision","cache-reflection.txt")
add("cache-revision-review","assistant","采用参与者的二次出现才建表和有界 LRU。实现用最多 16 项的小表线性比较，并非哈希表；1 MiB 是缓存行位置的总容量上限，元数据和构建临时空间另计。1.4% 写后查询差异处于波动内，不能断言写负载正收益；13.6% 是整体查询差值，不能单独证明帧解码占比。240 KB 也不证明 M 成本可忽略。‘只失效不新增’若失效后正确重建并不会漏 INSERT；真正缺陷是未失效/未正确更新。")
def cache_excerpt(report):
    transcript=report["participant_sequence"]["transcript"]
    query=next(t["request"]["sql"] for t in transcript if t["request"]["sql"].startswith("SELECT"))
    operations=[{"sql":"SAME_QUERY" if t["request"]["sql"]==query else t["request"]["sql"],"response":t["response"]} for t in transcript]
    return {"measurement_scope":report["measurement_scope"],"source_sha256":report["source_sha256"],"passed":report["passed"],
      "participant_sequence":{"passed":True,"query_sql":query,"operations":operations},"trials":report["trials"],"warming_note":report.get("warming_note","Original first-use construction")}
for filename in ("cache-experiment-result.json","cache-experiment-two-hit.json"):
    report=read(ROOT/filename)
    meds={label:{scenario:statistics.median(item["query_seconds"] for trial in report["trials"] if trial["variant"]==label for item in trial["results"] if item["scenario"]==scenario)
       for scenario in ("one_percent_repeat","ninety_nine_percent_repeat","write_before_every_query","unique_filter_values")} for label in ("no_cache","cache")}
    result(filename,ROOT/filename,cache_excerpt(report),"所有预期查询结果通过。各负载三轮查询耗时中位数："+compact(meds),"Every actual SQL operation/response and all six trials; SAME_QUERY expands to the embedded query_sql. Repeated request envelopes and duplicated participant text omitted.")
negative=read(ROOT/"cache-negative-controls.json")
result("cache-negative-controls",ROOT/"cache-negative-controls.json",{**{k:v for k,v in negative.items() if k!="cases"},"cases":[{k:v for k,v in case.items() if k!="transcript"} for case in negative["cases"]]},"故意遗漏 UPDATE 失效和故意遗漏 ROLLBACK 失效的两个临时错误版本，均被实际序列检出。生产源码没有保留这些变异。","Both deliberate defects and complete first failing SQL/observed/expected responses; preceding repeated warming requests omitted.")
add("cache-retest-result","assistant","二次准入复测将每阶段查询执行三遍（首次登记、构建、命中）再做修改；全部返回符合原预测。1% 重复查询三轮中位 0.174096→0.00802848 秒，99% 为 0.447391→0.348920 秒，一次性条件为 0.178582→0.164320 秒，写后查询为 0.0528965→0.0567527 秒。后者仍有波动/小额开销，不能宣称所有负载都获益。两个遗漏失效的临时错误版本分别在更新后和回滚后被检出。")

add("precision-question","assistant","为加速距离计算，我正在试验“float32 粗算只排除确定更差的候选，其余仍用 double 算准确距离”。请设计一个能击穿“直接用 float32 距离排序”的具体反例，给出向量、主键、查询向量与正确顺序，并说明遇到溢出或非常接近的距离时应如何处理。")
participant("precision-overflow-plan","precision-prediction.txt")
add("precision-overflow-result","assistant","2 维反例以及 Agent 补零后的 32/128 维，共 18 次实际 exact/ann 查询均返回 id=2；直接 float32 排序的错误模型返回 id=1。32/128 维会经过新 SIMD 通道。输出距离使用存储后的 float32 值，所以十进制 1.9e19 的实际输出并非数学实数的精确十进制值。")
add("precision-finite-question","assistant","请再设计一个所有中间结果都有限，但 float32 把不同平方距离压成并列的反例，并预测正确顺序；固定相对余量 1e-5 能否直接保证任意维度安全？")
participant("precision-finite-plan","precision-finite-answer.txt")
add("precision-bound-question","assistant","再补安全余量的判断：固定相对值 1e-5 能否保证所有维度、所有累加顺序不会误删真正的 TopK？请说明需要怎样的误差依据；若暂时无法证明，应怎样处理。")
participant("precision-bound-revision","precision-bound-answer.txt")
finite=read(ROOT/"finite-precision-result.json")
counter=finite["agent_designed_fixed_margin_counterexample"]
add("precision-actual-counterexample","assistant","有限值反例在 2/32/128 维均返回 2、1。Agent 另外构造并实际运行 4096 维累积误差反例："+compact(counter)+"。不能把有限值吞掉小项说成下溢；n·u 是特定误差模型的一阶上界，不是所有输入实际误差。double 门槛不能直接当成另一个同等 float32 误差；求和 γ_n 还没覆盖减法、平方和绝对下溢项。")
add("precision-counterexample-question","assistant","对于候选 double 平方距离 1.000015199188、门槛 1.000016212529、粗算 1.000030398369，固定 1e-5 会错误排除。请解释错删并写出最终认可的规则，注意浮点部分和不能未经修正就当严格下界。")
participant("precision-counterexample-reflection","precision-final-reflection.txt")
add("precision-lower-bound-question","assistant","若针对实际路径已证明 ĉ ≤ (1+δ)c + ε，其中 ε 是绝对误差项，如何构造真实平方距离 c 的安全下界？下界恰好等于 double 门槛 T 能否丢弃？请考虑主键并列规则，不能只拿求和 γ_n 代替完整路径分析。")
participant("precision-lower-bound","precision-lower-bound-answer.txt")
add("precision-final-review","assistant","最后的实数不等式推导与 L=T 时保留候选的方向正确。实现计算下界还必须保守处理下界运算自身的舍入。本实现不直接计算该除法，而用保守上界 rough > T*(1+delta)+epsilon 严格排除；delta=8*(n+4)*float_epsilon，epsilon=16*n*float_min_normal，限定 32–4096 维。这个宽裕界包含整个路径及 double 参考计算/比较的舍入，非有限值和不能证明更差者重算 double。带证明的常数当然可以安全，不能泛称任何常数都无用；未知重结合路径需重新分析，不能泛称所有重结合都无界。前例小项是 1/8 ulp，小于半 ulp。用户提出的命中率自适应关闭尚未实现，不作为完成项。")
overflow=read(ROOT/"precision-case-result.json")
overflow_selected={k:v for k,v in overflow.items() if k not in ("prediction","cases")}
overflow_selected["inputs"]="id1=[2.0e19,其余0]，id2=[1.9e19,其余0]，查询全0；分别2/32/128维，K=1。"
overflow_selected["cases"]=[{**{k:v for k,v in case.items() if k!="transcript"},"query_responses":[t["response"] for t in case["transcript"] if t["request"]["sql"].startswith("SELECT")]} for case in overflow["cases"]]
result("precision-overflow",ROOT/"precision-case-result.json",overflow_selected,"18 次实际查询均返回 id=2；float32-only 错误排序模型为 id=1。","Input vectors, all eighteen actual query responses and every model/actual comparison; repeated zero-filled SQL text omitted.")
finite_selected={"kind":finite["kind"],"binary_sha256":finite["binary_sha256"],"passed":finite["passed"],"agent_designed_fixed_margin_counterexample":counter,
 "inputs":"2/32/128维：id1=[2^63,2^50,后续补0]，id2=[2^63,0,后续补0]。4096维：id1仅坐标0为 heap_vector_first；id2坐标0=1，正的16倍数坐标为 candidate_small_coordinate，其余0；查询全0。数值见 counterexample。",
 "cases":[{k:c[k] for k in ("dimensions","expected_ids","actual_rows","queries","passed","authorship")} for c in finite["cases"]]}
result("precision-finite-and-long-sum",ROOT/"finite-precision-result.json",finite_selected,"2/32/128/4096 维真实查询全部通过，Top2 为 [2,1]，Top1 为 2。4096 维固定 1e-5 筛选会误删，而当前完整路径保守界保留候选并重算。","Input generation is embedded as sparse vectors; complete per-case observed rows and the kernel counterexample are retained. Repeated zero-filled SQL texts and duplicated participant messages omitted.")

add("release-question","assistant","如何决定今天是否使用最后一次提测：Docker 三轮查询旧版 0.771/0.792/0.810 秒、新版 0.625/0.628/0.694 秒；写入旧版 0.797/0.866/0.793 秒、新版 0.817/0.842/0.822 秒。核心约快 2.4 倍、端到端约 1.26 倍。请提出发布判据和追加验证方案，区分已支持与不能保证的结论。")
participant("release-plan","release-prediction.txt")
add("release-plan-review","assistant","按用户判据执行交替五轮，核对所有功能/专项/崩溃/资源检查、源码与镜像身份。0.51秒依赖两个口径可合并的假设，尚非测量；无官方基线和同口径资源不能估计真实 ΔE。此前给用户的表格没有 B/M，不代表本地没有测量；此处补附 cgroup 观测。用户提供说明的顶部择优替换提示与后文最终版本条款存在差别，不能据此保证旧分是绝不会降低的下限。已锁定确认的本轮基线是 0538918 的 E=2711.933059、Agent=1.5。")
add("release-five-question","assistant","五轮查询中位 0.7803→0.6253秒，写入0.8147→0.8115，cgroup峰值中位11.11→11.01MB，本地设备写字节相同；功能、崩溃、资源检查通过。首次查询约1.46/1.48ms，预热后0.88/0.68ms，未独立测出0.51秒固定项。请核对本地发布判据并修正此前推断。")
participant("release-reflection","release-reflection.txt")
add("release-final-review","assistant","参与者要求补确认的专项在 query_regression 输出中明确为 cached_visibility、numeric_rank（overflow/finite_tie/accumulated_error）、exact_oracle，均通过。正式提交前保存镜像和源码摘要，再核对 Git 对象与远端 SHA。0.51秒应表述为未证实而非不存在；单次查询延迟不能分解解析/扫描/输出。峰值微降可能包含分配/页缓存归属和噪声，不证明缓存自身零成本。归一化 f 的理论最大差值不等于官方 ΔE。最后修正长 INSERT 的有界字符串扫描后重新构建并完整复测；下面 release 实验才绑定最终源码，前一五轮仍是中间版本证据。")
def benchmark_excerpt(report):
    if "docker" not in report:
        return {"kind":report["kind"],"passed":report["passed"],"median":report["median"],"trials":[{"variant":t["variant"],"result":t["result"]} for t in report["trials"]]}
    return {"kind":report["kind"],"passed":report["passed"],"median":report["median"],"limits":report.get("limits","Local core timings; generator/oracle RSS is not database M"),
      "images":{t["variant"]:t["executable_or_image"] for t in report["trials"]},
      "each_trial":{"rows":10000,"queries":1000,"dimension":128,"recall_unfiltered":1,"recall_filtered":1,"exact_topk_and_distances_verified":all(t["exact_topk_and_distances_verified"] for t in report["trials"]),"durable_rows_bitwise_verified":min(t["durable_rows_bitwise_verified"] for t in report["trials"])},
      "trials":[{**{k:t[k] for k in ("variant","seed","write_seconds","query_seconds","query_group_seconds")},
          "write_memory_peak":t["write_metrics"]["memory_peak_bytes"],"query_memory_peak":t["query_metrics"]["memory_peak_bytes"],"io_stat":t["query_metrics"]["io_stat"],
          "startup_diagnostics":{k:v for k,v in t.get("startup_diagnostics",{}).items() if k!="scope"}} for t in report["trials"]]}
for filename in ("docker-protocol.json","docker-protocol-final-five.json","release-protocol-five.json","release-core-five.json"):
    report=read(ROOT/filename)
    excerpt=benchmark_excerpt(report)
    if filename.startswith("docker-"):
        excerpt["resource_medians"]={label:{phase:statistics.median(t[phase+"_metrics"]["memory_peak_bytes"] for t in report["trials"] if t["variant"]==label) for phase in ("write","query")} for label in ("baseline","candidate")}
        if "startup_diagnostics" in report["trials"][0]:
            excerpt["startup_medians"]={label:{metric:statistics.median(t["startup_diagnostics"][metric] for t in report["trials"] if t["variant"]==label) for metric in ("first_query_after_load_seconds","same_query_after_warmup_seconds")} for label in ("baseline","candidate")}
        excerpt["trials"]=[{k:t[k] for k in ("variant","seed","write_seconds","query_seconds")} for t in report["trials"]]
    result(filename,ROOT/filename,excerpt,"通过；中位耗时（秒）："+compact(report["median"]),"All round time totals and correctness flags; intermediate reports summarize resource/startup medians, final release retains every round's peak/I/O/startup observations. Individual latency arrays omitted.")
for filename in ("release-core-and-parser.json","release-resource.json","release-stdio.json","release-official-public.json"):
    report=read(ROOT/filename)
    result(filename,ROOT/filename,report,"实际退出码 0；原始 stdout 包含通过结果。","Complete command/exit/stdout/stderr receipt.")

memory=read(ROOT/"memory-recheck.json")
memory_selected={"passed":memory["passed"],"seed":6121,"observer":"Separate read-only helper cgroup; same final images; alternating baseline/candidate order",
 "columns":["variant","write_peak_bytes","query_peak_bytes","query_seconds"],
 "trials":[[t["variant"],t["write_metrics"]["memory_peak_bytes"],t["query_metrics"]["memory_peak_bytes"],t["query_seconds"]] for t in memory["trials"]],
 "all_exact_queries_verified":all(t["exact_topk_and_distances_verified"] for t in memory["trials"]),
 "durable_rows_each":min(t["durable_rows_bitwise_verified"] for t in memory["trials"]),"device_written_bytes_each":6029312}
result("release-memory-recheck",ROOT/"memory-recheck.json",memory_selected,
 "原五轮 seed=6121 的查询峰值 11096064→12124160 字节，增长9.3%，触发参与者5%复核线。把采样助手移出被测cgroup，同种子三组复核峰值变化为−6.2%、−1.6%、+0.5%，全部正确性校验通过。未复现异常，解除本地阻塞；不能证明原异常完全由助手造成，也不保证官方M不升。",
 "All six memory observations and query totals; complete I/O and latency records archived. Not pooled with the original five-round timing sample.")

data["topic_groups"]=[
 {"id":"topk","topic":"有界候选维护、输入顺序和等距接纳反例","participant_ids":["u1","u2","u3","u4"],"note":"沿用原始13条对话，整条 TopK 修正链不拆开计数。"},
 {"id":"crash","topic":"未确认提交、重试与恢复物理证据","participant_ids":["tx-plan","tx-reflection"]},
 {"id":"cache","topic":"过滤候选缓存的收益、失效和二次准入","participant_ids":["cache-plan","cache-revision"]},
 {"id":"precision","topic":"粗算的溢出、舍入误并列与可证排除边界","participant_ids":["precision-overflow-plan","precision-finite-plan","precision-bound-revision","precision-counterexample-reflection","precision-lower-bound"]},
 {"id":"release","topic":"用测量、风险和一致性检查决定发布","participant_ids":["release-plan","release-reflection"]}]
# Resolve historical ids from their actual records, rather than assuming labels.
data["topic_groups"][0]["participant_ids"]=[m["id"] for m in original["conversations"] if m["role"]=="user"]
data["reproduction"]={"official":"python3 protocol_check/run.py --image <built-image> --output <new-directory>",
 "supplemental":"core_tests, parser_tests, query_regression, resource_test, tests/stdio_regression.py, tests/benchmark_protocol.py",
 "note":"Official files unchanged. Python NumPy is an external local benchmark-oracle dependency, not a runtime dependency. Supporting scripts/logs retained in docs/artifacts/learning-20261112."}
data["evidence_locations"]=[]
for identifier,question in read(ROOT/"actual-questions.json").items():
    message=next(m for m in conversations if m["id"]==identifier)
    message["content"]=question
    message["record_type"]="Actual Agent question from request_user_input_async"
next(m for m in conversations if m["id"]=="tx-question")["record_type"]="Actual Agent question from previous participant learning turn"
navigation_ids={data["topic_groups"][0]["participant_ids"][-1],"tx-reflection","cache-revision","precision-lower-bound","release-reflection"}
for index,message in enumerate(conversations):
    if message["role"]=="user" and message["id"] in navigation_ids:
        # A navigation example, not a grading instruction. All exact text remains.
        meaningful=[line for line in message["content"].splitlines() if len(line)>20]
        excerpt=(meaningful[0] if meaningful else message["content"])[:90]
        data["evidence_locations"].append({"label":message["id"],"pointer":f"/conversations/{index}/content","exact_excerpt":excerpt})
for index,experiment in enumerate(data["experiments"]):
    if "summary" in experiment and experiment["id"] in ("transaction-final","cache-experiment-two-hit.json","precision-finite-and-long-sum","release-protocol-five.json","release-core-and-parser.json"):
        data["evidence_locations"].append({"label":experiment["id"],"pointer":f"/experiments/{index}/summary","exact_excerpt":experiment["summary"][:90]})

# Validate identity/provenance, exact excerpts, referenced artifacts, JSON and size.
assert [m for m in conversations[:len(original["conversations"])]]==original["conversations"]
for identifier,filename in message_sources.items():
    expected=transaction["participant_answer"] if identifier=="tx-plan" else actual(filename)
    assert next(m["content"] for m in conversations if m["id"]==identifier)==expected
for entry in data["evidence_locations"]:
    current=data
    for part in entry["pointer"].split("/")[1:]:current=current[int(part)] if isinstance(current,list) else current[part]
    assert isinstance(current,str) and entry["exact_excerpt"] in current and len(entry["exact_excerpt"])<=240
for experiment in data["experiments"]:
    assert sha((REPO/experiment["artifact"]).read_bytes())==experiment["sha256"]
raw=(compact(data)+"\n").encode("utf-8")
print(json.dumps({"bytes":len(raw),"participant_messages":sum(m["role"]=="user" for m in conversations),"experiments":len(data["experiments"])}))
if len(raw)>128*1024:
    (ROOT/"draft-material.json").write_bytes(raw)
    print(compact({"sections":{k:len(compact(v).encode()) for k,v in data.items()},"experiments":[[x["id"],len(compact(x).encode())] for x in data["experiments"]]}))
assert len(raw)<=128*1024,"material exceeds official size cap; do not silently truncate"
for path in (REPO/"agent/conversation.json",REPO/"conversation.json"):path.write_bytes(raw)
digest=sha(raw)
(REPO/"agent/material.sha256").write_bytes(f"{digest}  agent/conversation.json\n{digest}  conversation.json\n".encode("ascii"))
validation={"passed":True,"material_sha256":digest,"bytes":len(raw),"limit_bytes":128*1024,"identical_copies":True,
 "participant_messages":sum(m["role"]=="user" for m in conversations),"experiments":len(data["experiments"]),"exact_evidence_pointers_checked":len(data["evidence_locations"]),
 "actual_user_sources_preserved":message_sources,"source_manifest_matches_tested_files":True,"official_score_claimed":False}
save_json(DEST/"material-validation.json",validation)
shutil.copyfile(Path(__file__),DEST/Path(__file__).name)
print(json.dumps(validation,ensure_ascii=False))
