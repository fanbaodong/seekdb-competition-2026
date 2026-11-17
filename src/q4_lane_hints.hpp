#pragma once
#include <immintrin.h>
#include <cstdint>
#include <algorithm>
struct Q4LaneHints {
 alignas(32) uint16_t scores[32],rows[32];
 Q4LaneHints(){std::fill_n(scores,32,uint16_t(65535));std::fill_n(rows,32,uint16_t(65535));}
 __attribute__((target("avx2"))) void offer(const uint16_t* values,size_t first,size_t count){
  const __m256i bias=_mm256_set1_epi16(-32768),unknown=_mm256_set1_epi16(-1);
  for(size_t half=0;half<32;half+=16){
   const __m256i lane=_mm256_setr_epi16(0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15);
   const __m256i ordinal=_mm256_add_epi16(lane,_mm256_set1_epi16(int(half)));
   const __m256i valid=_mm256_cmpgt_epi16(_mm256_set1_epi16(int(count)),ordinal);
   const __m256i score=_mm256_blendv_epi8(unknown,_mm256_loadu_si256(reinterpret_cast<const __m256i*>(values+half)),valid);
   const __m256i old=_mm256_load_si256(reinterpret_cast<const __m256i*>(scores+half));
   const __m256i better=_mm256_cmpgt_epi16(_mm256_xor_si256(old,bias),_mm256_xor_si256(score,bias));
   const __m256i row=_mm256_add_epi16(ordinal,_mm256_set1_epi16(int(first)));
   const __m256i oldrow=_mm256_load_si256(reinterpret_cast<const __m256i*>(rows+half));
   _mm256_store_si256(reinterpret_cast<__m256i*>(scores+half),_mm256_min_epu16(old,score));
   _mm256_store_si256(reinterpret_cast<__m256i*>(rows+half),_mm256_blendv_epi8(oldrow,row,better));
  }
 }
};
