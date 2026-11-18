#pragma once
#include "q7_screen.hpp"
#include "q7_dot.hpp"
#include <array>
#include <climits>
#include <cstdio>

namespace q7_tiles {
constexpr size_t lanes = 32;
struct ScanStats { size_t scanned=0, screened=0, rejected=0; };
inline size_t round_rows(size_t rows) { return (rows + lanes - 1) / lanes * lanes; }

inline void pack_nibbles(std::vector<uint8_t>& code, size_t width) {
    for (size_t j=0; j<code.size(); j+=8) {
        for (size_t k=0; k<4; ++k) {
            const unsigned low=code[j+k] >> 3;
            const unsigned high=code[j+4+k] >> 3;
            code[j/2+k]=static_cast<uint8_t>(low | (high << 4));
        }
    }
    std::fill(code.begin()+width, code.end(), 0);
}

// Each dword holds four adjacent coordinates from one row. A 128-byte strip
// covers those coordinates for 32 rows. Tail rows and coordinates are zero.
inline void store(uint8_t* codes, size_t stride, size_t row, const uint8_t* code) {
    auto tile = codes + (row / lanes) * lanes * stride;
    for (size_t j = 0; j < stride; j += 4)
        std::memcpy(tile + lanes*j + 4*(row % lanes), code+j, 4);
}
// Four source rows per SSE register; all arithmetic is exact signed int32.
// Source codes are 0..127 and shifted query bytes are -64..63, so the
// maddubs adjacent-pair sum never saturates signed int16.
__attribute__((target("ssse3")))
inline void scores32_ssse3(const uint8_t* tile, size_t stride, const q7::Query& q,
                           const int32_t* stat, int32_t* out) {
#ifdef MVDB_Q7_PATH_DIAGNOSTIC
    static bool reported=false;
    if(!reported){std::fprintf(stderr,"Q7_TILES_SSSE3 kernel reached\n");reported=true;}
#endif
    __m128i dot[8] = {};
    const auto ones=_mm_set1_epi16(1);
    for(size_t j=0;j<stride;j+=4){
        int word;std::memcpy(&word,q.shifted.data()+j,4);
        const auto query=_mm_set1_epi32(word);
        for(size_t l=0;l<8;++l){
            const auto code=_mm_loadu_si128((const __m128i*)(tile+lanes*j+l*16));
            dot[l]=_mm_add_epi32(dot[l],_mm_madd_epi16(_mm_maddubs_epi16(code,query),ones));
        }
    }
    for(size_t l=0;l<8;++l){
        const auto norm=_mm_add_epi32(_mm_set1_epi32(q.norm),_mm_loadu_si128((const __m128i*)(stat+4*l)));
        _mm_storeu_si128((__m128i*)(out+4*l),_mm_sub_epi32(norm,_mm_add_epi32(dot[l],dot[l])));
    }
}
// SSE2 baseline: widen unsigned source and signed query bytes, then use
// pmaddwd. Two adjacent pair sums form one source row's four-coordinate dot.
__attribute__((target("sse2")))
inline void scores32_sse2(const uint8_t* tile,size_t stride,const q7::Query& q,
                          const int32_t* stat,int32_t* out){
#ifdef MVDB_Q7_PATH_DIAGNOSTIC
    static bool reported=false;
    if(!reported){std::fprintf(stderr,"Q7_TILES_SSE2 kernel reached\n");reported=true;}
#endif
    __m128i dot[8]={};const auto zero=_mm_setzero_si128();
    for(size_t j=0;j<stride;j+=4){
        int word;std::memcpy(&word,q.shifted.data()+j,4);
        const auto query=_mm_set1_epi32(word);
        const auto query16=_mm_unpacklo_epi8(query,_mm_cmpgt_epi8(zero,query));
        for(size_t l=0;l<8;++l){
            const auto code=_mm_loadu_si128((const __m128i*)(tile+lanes*j+l*16));
            auto lo=_mm_madd_epi16(_mm_unpacklo_epi8(code,zero),query16);
            auto hi=_mm_madd_epi16(_mm_unpackhi_epi8(code,zero),query16);
            lo=_mm_add_epi32(lo,_mm_srli_si128(lo,4));
            hi=_mm_add_epi32(hi,_mm_srli_si128(hi,4));
            lo=_mm_shuffle_epi32(lo,_MM_SHUFFLE(2,0,2,0));
            hi=_mm_shuffle_epi32(hi,_MM_SHUFFLE(2,0,2,0));
            dot[l]=_mm_add_epi32(dot[l],_mm_unpacklo_epi64(lo,hi));
        }
    }
    for(size_t l=0;l<8;++l){
        const auto norm=_mm_add_epi32(_mm_set1_epi32(q.norm),_mm_loadu_si128((const __m128i*)(stat+4*l)));
        _mm_storeu_si128((__m128i*)(out+4*l),_mm_sub_epi32(norm,_mm_add_epi32(dot[l],dot[l])));
    }
}
inline void update_hints_scalar(const int32_t* scores,int first,int32_t* minima,int32_t* row){
    for(int i=0;i<32;++i)if(scores[i]<minima[i]){minima[i]=scores[i];row[i]=first+i;}
}
inline uint32_t survivors_scalar(const int32_t* scores,double max_distance){
    const int32_t limit=max_distance<INT32_MAX?static_cast<int32_t>(max_distance):INT32_MAX;
    uint32_t live=0;for(unsigned i=0;i<32;++i)if(scores[i]<=limit)live|=uint32_t(1)<<i;
    return live;
}
__attribute__((target("avx2")))
inline void update_hints(const int32_t* scores, int first, int32_t* minima, int32_t* row) {
    for (int i=0;i<32;i+=8) {
        const auto s=_mm256_loadu_si256((const __m256i*)(scores+i));
        const auto m=_mm256_loadu_si256((const __m256i*)(minima+i));
        const auto r=_mm256_loadu_si256((const __m256i*)(row+i));
        const auto better=_mm256_cmpgt_epi32(m,s);
        const auto current=_mm256_add_epi32(_mm256_set1_epi32(first+i),_mm256_setr_epi32(0,1,2,3,4,5,6,7));
        _mm256_storeu_si256((__m256i*)(minima+i),_mm256_min_epi32(m,s));
        _mm256_storeu_si256((__m256i*)(row+i),_mm256_blendv_epi8(r,current,better));
    }
}
__attribute__((target("avx2")))
inline uint32_t survivors(const int32_t* scores, double max_distance) {
    const int32_t limit = max_distance < INT32_MAX ? static_cast<int32_t>(max_distance) : INT32_MAX;
    uint32_t dead=0;
    for (int i=0;i<32;i+=8) {
        const auto s=_mm256_loadu_si256((const __m256i*)(scores+i));
        dead |= uint32_t(_mm256_movemask_ps(_mm256_castsi256_ps(_mm256_cmpgt_epi32(s,_mm256_set1_epi32(limit)))))<<i;
    }
    return ~dead;
}
inline uint32_t low_bits(size_t n) {return n==32 ? UINT32_MAX : (uint32_t(1)<<n)-1;}

template<class Consider, class Worst>
void scan(const q7::Index& index, const std::vector<float>& radii, const q7::Query& query,
          size_t first, size_t end, Consider consider, Worst worst, ScanStats* stats=nullptr) {
    if(first == end) return;
    const size_t low = first/32*32, high = round_rows(end);
    const auto hints_kernel=__builtin_cpu_supports("avx2") ? update_hints : update_hints_scalar;
    const auto survivor_kernel=__builtin_cpu_supports("avx2") ? survivors : survivors_scalar;
    std::vector<int32_t> scores(high-low);
    if(stats){stats->scanned+=end-first;stats->screened+=end-first;}
    std::array<int32_t,32> minima, hint;
    minima.fill(INT32_MAX); hint.fill(-1);
    const bool vnni=__builtin_cpu_supports("avxvnni");
    const bool avx2=__builtin_cpu_supports("avx2");
    const auto kernel = avx2 ? (index.nibbles ? (vnni?score_vnni<true,1>:score_avx2<true>) : (vnni?score_vnni<false,1>:score_avx2<false>)) : (__builtin_cpu_supports("ssse3") ? scores32_ssse3 : scores32_sse2);
    const size_t code_stride=index.nibbles ? index.stride/2 : index.stride;
    const auto pair_kernel=index.nibbles ? score_vnni<true,2> : score_vnni<false,2>;
    for (size_t pos=low;pos<high;) {
        const bool paired=avx2 && vnni && high-pos>=64;
        auto dst=scores.data()+pos-low;
        (paired ? pair_kernel : kernel)(index.codes.data()+pos*code_stride,index.stride,query,index.source_stat.data()+pos,dst);
        const size_t next=pos+(paired?64:32);
        for(;pos<next;pos+=32) {
            dst=scores.data()+pos-low;
            if(pos>=first && pos+32<=end) hints_kernel(dst,int(pos),minima.data(),hint.data());
            else for(size_t row=std::max(pos,first);row<std::min(pos+32,end);++row) {
                const auto lane=row-pos;
                if(dst[lane]<minima[lane]){minima[lane]=dst[lane];hint[lane]=int(row);}
            }
        }
    }
    // Ordering only. Both passes consult exactly the same visible row range.
    for (int row:hint) if(row>=0) consider(size_t(row));
    double cached=-1, normalized=INFINITY;
    for (size_t pos=low;pos<high;pos+=32) {
        const double bound=worst();
        if(bound!=cached){cached=bound;normalized=index.normalized_threshold(bound,query);}
        const double total=q7::add_up(normalized,radii[pos/32]);
        uint32_t live = survivor_kernel(scores.data()+pos-low,q7::mul_up(total,total));
        if(pos<first) live &= ~low_bits(first-pos);
        if(end-pos<32) live &= low_bits(end-pos);
        if(stats) stats->rejected+=std::min(pos+32,end)-std::max(pos,first)-size_t(__builtin_popcount(live));
        while(live) {
            unsigned lane=__builtin_ctz(live); live&=live-1;
            if(int(pos+lane)!=hint[lane]) consider(pos+lane);
        }
    }
}
}
