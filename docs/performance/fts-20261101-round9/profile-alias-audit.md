# Round 9 构建采样：模板符号合并核验

日期：2026-11-01。此记录仅解释已有离线采样，不包含新增性能测试或源码修改。

## 结论

`perf` 显示的 `ObOptParamHint::OptParamType::at` 不能据此解释为优化器 hint 扫描瓶颈；显示的比较函数指针数组 `at` 也不能据此解释为排序 Compare 仍反复读取比较函数表。基线二进制将机器码相同的模板实例合并到了相同地址，采样显示的是其中一个符号名称。实际调用方必须结合调用栈和源码确认。

本轮 **candidate2 未纳入 CompactBlock 数组直接访问、BatchRowIter 或 BatchResultHolder 改动**。此次核验不扩大本轮实现范围，也不据此宣称候选2消除了 hint 扫描开销。

## 输入和核验方式

- 已有采样：`/home/fbd2451702/fts-build-setup/round9-baseline-build.data`。
- 采样方式由 `profile_round9_build.sh` 记录：`cpu-clock:u`、499 Hz、`--call-graph fp`。
- 分析工具：`/usr/lib/linux-tools/6.8.0-147-generic/perf`。
- 符号核对二进制：`/home/fbd2451702/fts-build-setup/seekdb-round8-candidate3`。
- 已保存的基线二进制 SHA256：`d467d863faad372f86debbd9df2fbfad427bc869569a05c6f81321cadd7d9e7e`，见 `round9-c1-fresh-old1-binary.sha256`。
- 本次只运行离线 `perf report`、`nm -C` 和源码读取；没有启动数据库、重新采样或编译。

调用树读取命令：

```bash
/usr/lib/linux-tools/6.8.0-147-generic/perf report \
  --stdio --no-children --percent-limit 1 \
  -i /home/fbd2451702/fts-build-setup/round9-baseline-build.data \
  --sort symbol --call-graph graph,0.1,caller
```

符号地址核对命令：

```bash
nm -C /home/fbd2451702/fts-build-setup/seekdb-round8-candidate3 |
  grep 'ObIArrayWrap' |
  grep -E '(OptParamType|ObExpr|<int>|ObDatumAccessContext)' |
  grep 'at(long) const'
```

`perf report` 显示约 5K 样本，丢失样本为 0。以下百分比来自同一份采样的 self overhead 或所标明的调用树分支；它们不是独立测得的优化收益。

## 已确认的同地址符号

| 地址 | `nm -C` 中的模板实例 |
| --- | --- |
| `0x1c71960` | `ObIArrayWrap<ObOptParamHint::OptParamType>::at(long) const` |
| `0x1c71960` | `ObIArrayWrap<int>::at(long) const` |
| `0x1adfab0` | `ObIArrayWrap<int (*)(ObDatum const&, ObDatum const&, int&, ObDatumAccessContext const*)>::at(long) const` |
| `0x1adfab0` | `ObIArrayWrap<ObExpr*>::at(long) const` |

表中省略公共命名空间以便阅读。地址一致直接证明显示名称并不能唯一标识实际数组类型；调用栈进一步确定了此处的实际访问对象。

## 实际调用方

### 1.94%：CompactBlock 列元数据

显示名称为 `ObIArrayWrap<ObOptParamHint::OptParamType>::at(long) const`。调用树主要经过：

```text
ObSortOp::scan_all_then_sort_batch
  ObCompactStore::add_batch
    ObCompactBlockWriter::add_row
      inner_add_row<uint16_t>
        inner_process_datum<uint16_t>

ObSortOpImpl::do_dump
  ObCompactStore::add_row
    ObCompactBlockWriter::inner_build_from_stored_row<uint16_t>

ObSortOpImpl::ems_heap_next
  ObCompactStore::get_next_row
    ObCompactBlockReader::get_row
      get_stored_row<uint16_t>
```

源码对应对象为 `ChunkRowMeta::column_length_` 和 `column_offset_`，均为 `ObFixedArray<int32_t, ObIAllocator>`。其 `operator[]` 转发到 `at()`。例如 writer 的 `inner_process_datum` 会为同一列多次读取长度，并在固定长度列读取偏移；reader 的 `get_stored_row` 也读取这两个数组。

定位文件：

- `src/sql/engine/basic/chunk_store/ob_compact_block_writer.cpp`：`inner_add_row`、`inner_process_datum`、`get_row_stored_size`。
- `src/sql/engine/basic/chunk_store/ob_compact_block_reader.cpp`：`get_stored_row`。
- `src/sql/engine/basic/chunk_store/ob_chunk_block.h`：`ChunkRowMeta` 的数组类型。
- `src/oblib/lib/container/ob_fixed_array.h`：`operator[]` 到 `at()` 的转发。

没有发现这一采样分支进入 hint 查找逻辑。

### 1.99%：表达式指针数组

显示名称为比较函数指针数组的 `at(long) const`。其中 PX 工作线程分支约为 1.84%；不能将 1.84% 与 1.99% 相加。具体调用方包含：

| 实际调用方 | 对应数组及采样分支 |
| --- | --- |
| `ObBatchRowIter::get_next_row(ObEvalCtx&, const ObOpSpec&)` | `spec.output_`；直接 `at` 分支约 0.28% |
| `ObCompactBlockWriter::inner_add_row` 等 | `exprs`；`ObCompactStore::add_batch` 下相关分支约 0.32% |
| `ObBatchResultHolder::restore` | `exprs_`；约 0.15% |
| `ObChunkDatumStore::Iterator::attach_rows<false>` | `exprs`；约 0.11% |
| `ObChunkDatumStore::BlockBufferWrap::append_row` | `exprs`；约 0.15% |

表中仅列出主要相关分支，非完整分摊；不据此推导精确可节省比例。`ObSortOpImpl::Compare` 已通过 `collation_data_`、`cmp_func_data_` 使用数组原始地址，本次没有重复实施前轮 Compare 改动。

## 范围和证据限制

- 此次确认的是调用路径和符号地址关系，未测量任何 CompactBlock 改动的收益。
- `at()` 的开销包括已有检查/调用边界；源代码中的 DEBUG 附加检查是否构成具体指令成本，还需针对相应构建产物分析，不能仅凭模板名称推断。
- 当前候选2验证和性能结果应只归因于候选2实际纳入的改动。本文的 CompactBlock、表达式数组访问观察尚未转化为源码修改。
- 写入本文前再次确认上述 CompactBlock reader/writer、`ob_operator.cpp`、`ob_batch_result_holder.cpp` 相对仓库 HEAD 没有工作区差异。
