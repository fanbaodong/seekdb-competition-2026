#pragma once
#include "q7_screen.hpp"

namespace q7_tiles {
// A lane accumulates four coordinate products for one row. Compact source
// bytes interleave two sets of four coordinates, each coded at 1/8 scale.
template<bool Compact>
__attribute__((target("avx2")))
inline void score_avx2(const uint8_t* tile, size_t stride, const q7::Query& q,
                       const int32_t* stat, int32_t* out) {
    __m256i dot[4] = {};
    const auto mask = _mm256_set1_epi8(15);
    const auto ones = _mm256_set1_epi16(1);
    for (size_t j=0; j<stride; j+=Compact ? 8 : 4) {
        int word;
        std::memcpy(&word,q.shifted.data()+j,4);
        const auto query=_mm256_set1_epi32(word);
        __m256i query_high{};
        if constexpr (Compact) {
            std::memcpy(&word,q.shifted.data()+j+4,4);
            query_high=_mm256_set1_epi32(word);
        }
        const auto strip=tile+32*(Compact ? j/2 : j);
        for (size_t lane=0; lane<4; ++lane) {
            const auto code=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(strip+32*lane));
            __m256i pairs;
            if constexpr (Compact) {
                const auto lo=_mm256_and_si256(code,mask);
                const auto hi=_mm256_and_si256(_mm256_srli_epi16(code,4),mask);
                pairs=_mm256_add_epi16(_mm256_maddubs_epi16(lo,query),_mm256_maddubs_epi16(hi,query_high));
            } else {
                pairs=_mm256_maddubs_epi16(code,query);
            }
            // Full codes are <=127, shifted query bytes are in [-64,63].
            // Each signed pair, including compact pairs, fits in int16.
            dot[lane]=_mm256_add_epi32(dot[lane],_mm256_madd_epi16(pairs,ones));
        }
    }
    for (size_t lane=0; lane<4; ++lane) {
        const auto norm=_mm256_add_epi32(_mm256_set1_epi32(q.norm),
            _mm256_loadu_si256(reinterpret_cast<const __m256i*>(stat+8*lane)));
        _mm256_storeu_si256(reinterpret_cast<__m256i*>(out+8*lane),
            _mm256_sub_epi32(norm,_mm256_slli_epi32(dot[lane],Compact ? 4 : 1)));
    }
}

// Two adjacent tiles share a query broadcast. Eight independent accumulators
// keep the VNNI dot-product instruction busy. The unpaired tail uses one tile.
template<bool Compact, size_t Tiles>
__attribute__((target("avx2,avxvnni")))
inline void score_vnni(const uint8_t* tile, size_t stride, const q7::Query& q,
                       const int32_t* stat, int32_t* out) {
    static_assert(Tiles==1 || Tiles==2);
    __m256i dot[Tiles*4] = {};
    const auto mask=_mm256_set1_epi8(15);
    for (size_t j=0; j<stride; j+=Compact ? 8 : 4) {
        int word;
        std::memcpy(&word,q.shifted.data()+j,4);
        const auto query=_mm256_set1_epi32(word);
        __m256i query_high{};
        if constexpr (Compact) {
            std::memcpy(&word,q.shifted.data()+j+4,4);
            query_high=_mm256_set1_epi32(word);
        }
        const auto strip=tile+32*(Compact ? j/2 : j);
        #pragma GCC unroll 8
        for (size_t lane=0; lane<Tiles*4; ++lane) {
            const size_t offset=(lane/4)*32*(Compact ? stride/2 : stride)+(lane%4)*32;
            const auto code=_mm256_loadu_si256(reinterpret_cast<const __m256i*>(strip+offset));
            if constexpr (Compact) {
                const auto lo=_mm256_and_si256(code,mask);
                const auto hi=_mm256_and_si256(_mm256_srli_epi16(code,4),mask);
                dot[lane]=_mm256_dpbusd_epi32(dot[lane],lo,query);
                dot[lane]=_mm256_dpbusd_epi32(dot[lane],hi,query_high);
            } else {
                dot[lane]=_mm256_dpbusd_epi32(dot[lane],code,query);
            }
        }
    }
    for (size_t lane=0; lane<Tiles*4; ++lane) {
        const auto norm=_mm256_add_epi32(_mm256_set1_epi32(q.norm),
            _mm256_loadu_si256(reinterpret_cast<const __m256i*>(stat+8*lane)));
        _mm256_storeu_si256(reinterpret_cast<__m256i*>(out+8*lane),
            _mm256_sub_epi32(norm,_mm256_slli_epi32(dot[lane],Compact ? 4 : 1)));
    }
}
}
