#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <iostream>
#include <random>
#include <type_traits>
#include <vector>
#define OB_SUCCESS 0
#define OB_ALLOCATE_MEMORY_FAILED -4013
#define OB_FAIL(x) ((ret=(x))!=0)
#define OB_ISNULL(x) ((x)==nullptr)
#define MEMCPY std::memcpy
struct Datum { int pack_=777; const char *ptr_=nullptr; bool null=false; bool is_null() const{return null;} };
struct Desc { bool diff_; uint8_t count_; };
struct ObStringDiffHeader {
  struct LeftToRight {};
  uint16_t string_size_=0, diff_desc_cnt_=0, length_=0;
  std::vector<Desc> diff_descs_;
  std::vector<char> common;
  const char *common_data() const{return common.data();}
  bool is_hex_packing() const{return false;}
  template<class Predicate> void copy_string(LeftToRight,Predicate predicate,const char *data,char *dest) const {
    size_t offset=0, src=0;
    for(auto segment:diff_descs_) {
      if(predicate(segment.diff_)) {
        std::memcpy(dest+offset,data+src,segment.count_); src+=segment.count_;
      }
      offset+=segment.count_;
    }
  }
};
struct Allocator {
  void *memory=nullptr; bool fail=false; size_t bytes=0;
  void *alloc(size_t n){bytes=n;return fail?nullptr:(memory=std::malloc(n));}
  ~Allocator(){std::free(memory);}
};
struct Context { Allocator *allocator_; bool nulls=false;
  bool has_extend_value() const{return nulls;}
  bool is_fix_length() const{return true;}
};
int decode(const ObStringDiffHeader *header_,const Context &ctx,const unsigned char *col_data,
           const int32_t *row_ids,int64_t row_cap,Datum *datums) {
  int ret=0; const int64_t data_offset=0;
    const uint16_t string_size = header_->string_size_;
    const static uint16_t min_buf_size = 128;
    const bool short_fixed_batch = ctx.is_fix_length() && !header_->is_hex_packing()
        && string_size <= min_buf_size && header_->diff_desc_cnt_ <= min_buf_size && row_cap > 1;
    // Each datum owns only string_size bytes. Keep 16-byte alignment between
    // short cells instead of spreading 16-byte IDs over 128-byte slots.
    // The allocation remains batch-owned; other decoder paths are unchanged.
    const int64_t buf_size = short_fixed_batch
        ? std::max<int64_t>(16, (static_cast<int64_t>(string_size) + 15) & ~15L)
        : std::max(string_size, min_buf_size);
    char *buf = nullptr;
    if (OB_FAIL(ret)) {
    } else if (OB_ISNULL(buf = static_cast<char *>(ctx.allocator_->alloc(buf_size * row_cap)))) {
      ret = OB_ALLOCATE_MEMORY_FAILED;
    } else if (short_fixed_batch) {
      // Short fixed-width cells share one segment layout. Decode that layout
      // once per batch, then initialize and patch each non-null row together.
      // Keep datum ownership and the original descriptor interpretation.
      char common_template[min_buf_size] = {};
      uint16_t dest_offsets[min_buf_size];
      uint16_t source_offsets[min_buf_size];
      uint8_t lengths[min_buf_size];
      int64_t patch_count = 0;
      uint16_t dest_offset = 0;
      uint16_t source_offset = 0;
      header_->copy_string(ObStringDiffHeader::LeftToRight(), std::logical_not<uint8_t>(),
          header_->common_data(), common_template);
      for (int64_t i = 0; i < header_->diff_desc_cnt_; ++i) {
        const auto &desc = header_->diff_descs_[i];
        if (desc.diff_) {
          dest_offsets[patch_count] = dest_offset;
          source_offsets[patch_count] = source_offset;
          lengths[patch_count++] = desc.count_;
          source_offset += desc.count_;
        }
        dest_offset += desc.count_;
      }
      const bool has_nulls = ctx.has_extend_value();
      // Dispatch once per batch for a single changed run in a 16-byte cell.
      // These layouts include document IDs but are not tied to an index or
      // benchmark. Every row is still decoded and null datums are preserved.
      if (string_size == 16 && patch_count == 1) {
        const auto decode_single_patch = [&](auto length_tag) {
          constexpr int length = decltype(length_tag)::value;
          for (int64_t i = 0; i < row_cap; ++i) {
            if (!has_nulls || !datums[i].is_null()) {
              char *dest = buf + i * buf_size;
              const unsigned char *source = col_data + data_offset + row_ids[i] * header_->length_;
              MEMCPY(dest, common_template, 16);
              MEMCPY(dest + dest_offsets[0], source + source_offsets[0], length);
              datums[i].pack_ = string_size;
              datums[i].ptr_ = dest;
            }
          }
        };
        switch (lengths[0]) {
#define DECODE_SINGLE_PATCH(N) case N: decode_single_patch(std::integral_constant<int, N>{}); return ret
          DECODE_SINGLE_PATCH(1);
          DECODE_SINGLE_PATCH(2);
          DECODE_SINGLE_PATCH(3);
          DECODE_SINGLE_PATCH(4);
          DECODE_SINGLE_PATCH(5);
          DECODE_SINGLE_PATCH(6);
          DECODE_SINGLE_PATCH(7);
          DECODE_SINGLE_PATCH(8);
          DECODE_SINGLE_PATCH(16);
#undef DECODE_SINGLE_PATCH
          default: break;
        }
      }
      for (int64_t i = 0; i < row_cap; ++i) {
        if (!has_nulls || !datums[i].is_null()) {
          char *dest = buf + i * buf_size;
          const unsigned char *source = col_data + data_offset + row_ids[i] * header_->length_;
          if (16 == string_size) {
            MEMCPY(dest, common_template, 16);
          } else {
            MEMCPY(dest, common_template, string_size);
          }
          for (int64_t patch = 0; patch < patch_count; ++patch) {
            char *to = dest + dest_offsets[patch];
            const unsigned char *from = source + source_offsets[patch];
            // Constant-size copies avoid a libc call for short changed runs.
            // memcpy also permits unaligned cell and segment boundaries.
            switch (lengths[patch]) {
              case 1: *to = *from; break;
              case 2: MEMCPY(to, from, 2); break;
              case 3: MEMCPY(to, from, 3); break;
              case 4: MEMCPY(to, from, 4); break;
              case 5: MEMCPY(to, from, 5); break;
              case 6: MEMCPY(to, from, 6); break;
              case 7: MEMCPY(to, from, 7); break;
              case 8: MEMCPY(to, from, 8); break;
              case 16: MEMCPY(to, from, 16); break;
              default: MEMCPY(to, from, lengths[patch]); break;
            }
          }
          datums[i].pack_ = string_size;
          datums[i].ptr_ = dest;
        }
      }
      return ret;
    }
    return ret;

}
int main(){
  std::mt19937 rng(20261102); size_t cases=0,checked=0;
  for(int width: {0,1,2,3,7,8,15,16,17,31,32,63,64,127,128}) {
    for(int shape=0;shape<40;++shape) {
      ObStringDiffHeader header; header.string_size_=width;
      std::vector<unsigned char> changed(width);
      for(int i=0;i<width;++i) {
        changed[i]=shape==0?0:shape==1?1:shape<19?(i>=width/2 && i<std::min(width,width/2+shape-2)):rng()%2;
      }
      // Derive metadata from an independent per-byte change mask.
      for(int i=0;i<width;) {
        int end=i+1; while(end<width && changed[end]==changed[i] && end-i<127)++end;
        header.diff_descs_.push_back({bool(changed[i]),uint8_t(end-i)});i=end;
      }
      header.diff_desc_cnt_=header.diff_descs_.size();
      std::vector<char> common_full(width);
      for(int i=0;i<width;++i){common_full[i]=char(rng());if(changed[i])++header.length_;else header.common.push_back(common_full[i]);}
      for(int cap: {2,3,31,128,1024}) for(bool nulls:{false,true}) for(bool fail:{false,true}) {
        const int stored_rows=cap+3;
        std::vector<std::vector<char>> expected(stored_rows,std::vector<char>(width));
        std::vector<unsigned char> cells(std::max(1,stored_rows*header.length_)); size_t pos=0;
        for(int row=0;row<stored_rows;++row)for(int col=0;col<width;++col){
          char value=changed[col]?char(rng()):common_full[col]; expected[row][col]=value;
          if(changed[col])cells[pos++]=static_cast<unsigned char>(value);
        }
        std::vector<int32_t> ids(cap); std::vector<Datum> datums(cap);
        for(int i=0;i<cap;++i){ids[i]=rng()%stored_rows;datums[i].null=nulls && i%3==0;}
        Allocator alloc;alloc.fail=fail;Context ctx{&alloc,nulls};
        int result=decode(&header,ctx,cells.data(),ids.data(),cap,datums.data());
        assert(result==(fail?OB_ALLOCATE_MEMORY_FAILED:0));
        for(int i=0;i<cap;++i){
          if(fail||datums[i].null){assert(datums[i].ptr_==nullptr && datums[i].pack_==777);}
          else {
            assert(datums[i].pack_==width);
            assert(datums[i].ptr_>=static_cast<char*>(alloc.memory));
            assert(datums[i].ptr_+width<=static_cast<char*>(alloc.memory)+alloc.bytes);
            if(width)assert(std::memcmp(datums[i].ptr_,expected[ids[i]].data(),width)==0);
            ++checked;
          }
        }
        ++cases;
      }
    }
  }
  std::cout<<"PASS cases="<<cases<<" decoded_rows="<<checked<<"\n";
}
