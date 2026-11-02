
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
int reference_report(
      const ObTabletID &tablet_id,
      const uint64_t target_table_id,
      const int64_t execution_id,
      const int64_t ddl_task_id,
      const int64_t data_format_version,
      ObTabletHandle &tablet_handle,
      ObSSTable *first_major_sstable)
{
  int ret = OB_SUCCESS;
  ObSSTableMetaHandle sst_meta_hdl;
  if (OB_UNLIKELY(!tablet_id.is_valid() || OB_INVALID_ID == target_table_id ||
                   execution_id < 0 || ddl_task_id < 0 || data_format_version < 0 || nullptr == first_major_sstable ||
                   !tablet_handle.is_valid())) {
    ret = OB_INVALID_ARGUMENT;
  } else if (OB_FAIL(first_major_sstable->get_meta(sst_meta_hdl))) {
  } else {
    const int64_t *column_checksums = sst_meta_hdl.get_sstable_meta().get_col_checksum();
    int64_t column_count = sst_meta_hdl.get_sstable_meta().get_col_checksum_cnt();
    for (int64_t retry_cnt = 10; retry_cnt > 0; retry_cnt--) { // overwrite ret
      if (OB_FAIL(ObTabletDDLUtil::report_ddl_checksum(tablet_id,
                                                      target_table_id,
                                                      execution_id,
                                                      ddl_task_id,
                                                      column_checksums,
                                                      column_count,
                                                      data_format_version))) {
      } else {
        break;
      }
    }
    ob_usleep(100L * 1000L);
  }
  return ret;
}
int candidate_report(
      const ObTabletID &tablet_id,
      const uint64_t target_table_id,
      const int64_t execution_id,
      const int64_t ddl_task_id,
      const int64_t data_format_version,
      ObTabletHandle &tablet_handle,
      ObSSTable *first_major_sstable)
{
  int ret = OB_SUCCESS;
  ObSSTableMetaHandle sst_meta_hdl;
  if (OB_UNLIKELY(!tablet_id.is_valid() || OB_INVALID_ID == target_table_id ||
                   execution_id < 0 || ddl_task_id < 0 || data_format_version < 0 || nullptr == first_major_sstable ||
                   !tablet_handle.is_valid())) {
    ret = OB_INVALID_ARGUMENT;
  } else if (OB_FAIL(first_major_sstable->get_meta(sst_meta_hdl))) {
  } else {
    const int64_t *column_checksums = sst_meta_hdl.get_sstable_meta().get_col_checksum();
    int64_t column_count = sst_meta_hdl.get_sstable_meta().get_col_checksum_cnt();
    for (int64_t retry_cnt = 10; retry_cnt > 0; retry_cnt--) { // overwrite ret
      if (OB_FAIL(ObTabletDDLUtil::report_ddl_checksum(tablet_id,
                                                      target_table_id,
                                                      execution_id,
                                                      ddl_task_id,
                                                      column_checksums,
                                                      column_count,
                                                      data_format_version))) {
      } else {
        break;
      }
    }
    // A successful report has already completed its synchronous SQL write.
    // Do not stall the merge DAG after publishing the checksum. Preserve the
    // existing backoff when all report attempts failed.
    if (OB_SUCCESS != ret) {
      ob_usleep(100L * 1000L);
    }
  }
  return ret;
}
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
