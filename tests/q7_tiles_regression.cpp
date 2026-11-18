#include "q7_tiles.hpp"

#include <algorithm>
#include <iostream>
#include <random>
#include <stdexcept>
#include <utility>

// Compare the production tile layouts and kernels with row-wise integer codes.
// Then compare filtered slices to an independent full sort of squared distances.
using Hits = std::vector<std::pair<double, size_t>>;
using Kernel = void (*)(const uint8_t*,size_t,const q7::Query&,const int32_t*,int32_t*);

static void check_case(size_t width, bool compact, std::mt19937& rng) {
    constexpr size_t count=133;
    std::vector<std::vector<float>> rows(count,std::vector<float>(width));
    for(auto& row:rows) for(float& x:row) x=float(int(rng()%501)-250)/17;
    rows[31]=rows[32]=rows[63]=rows[64]=rows[92];
    auto reference=q7::Index::build(rows);
    if (compact) reference.step=(reference.hi-reference.lo)/120;
    auto tiled=reference;
    const size_t padded=q7_tiles::round_rows(count);
    const size_t stride=compact?tiled.stride/2:tiled.stride;
    tiled.nibbles=compact;
    tiled.codes.assign(padded*stride,0);
    tiled.source_stat.resize(padded);
    std::vector<float> radius(padded/32,0);
    for(size_t i=0;i<count;++i){
        auto* ref=reference.codes.data()+i*reference.stride;
        const double residual=reference.normalized_code(rows[i],ref,&tiled.source_stat[i],compact);
        std::vector<uint8_t> code(ref,ref+reference.stride);
        if(compact) q7_tiles::pack_nibbles(code,width);
        q7_tiles::store(tiled.codes.data(),stride,i,code.data());
        radius[i/32]=std::max(radius[i/32],q7::float_up(residual));
    }

    const auto& target=rows[64];
    const auto q=reference.query(target);
    auto verify_kernel=[&](Kernel kernel,size_t block) {
        std::vector<int32_t> scores(block);
        for(size_t i=0;i+block<=padded;i+=block){
            kernel(tiled.codes.data()+i*stride,tiled.stride,q,tiled.source_stat.data()+i,scores.data());
            for(size_t j=0;j<block && i+j<count;++j)
                if(scores[j]!=reference.scalar_distance(i+j,q)) throw std::runtime_error("tile distance");
        }
    };
    if(!compact){
        verify_kernel(q7_tiles::scores32_sse2,32);
        if(__builtin_cpu_supports("ssse3")) verify_kernel(q7_tiles::scores32_ssse3,32);
    }
    if(__builtin_cpu_supports("avx2"))
        verify_kernel(compact?q7_tiles::score_avx2<true>:q7_tiles::score_avx2<false>,32);
    if(__builtin_cpu_supports("avxvnni")){
        verify_kernel(compact?q7_tiles::score_vnni<true,1>:q7_tiles::score_vnni<false,1>,32);
        verify_kernel(compact?q7_tiles::score_vnni<true,2>:q7_tiles::score_vnni<false,2>,64);
    }

    std::vector<double> dist(count);
    for(size_t i=0;i<count;++i) for(size_t j=0;j<width;++j) {
        const double delta=double(rows[i][j])-target[j];
        dist[i]+=delta*delta;
    }
    for(size_t first:{0,1,31,32,61,64,128}) for(size_t length:{0,1,30,32,33,64,127}) {
        const size_t end=std::min(first+length,count);
        for(size_t k:{1,10,32,37,256}){
            Hits truth,best;
            for(size_t i=first;i<end;++i) truth.emplace_back(dist[i],i);
            std::sort(truth.begin(),truth.end());
            truth.resize(std::min(truth.size(),k));
            q7_tiles::scan(tiled,radius,q,first,end,[&](size_t i){
                if(i<first||i>=end) throw std::runtime_error("row outside filter");
                best.emplace_back(dist.at(i),i);
                std::sort(best.begin(),best.end());
                if(best.size()>k) best.pop_back();
            },[&]{return best.size()==k?best.back().first:double(INFINITY);});
            if(best!=truth) throw std::runtime_error("filtered exact TopK");
        }
    }
}

int main() {
    std::mt19937 rng(74013);
    for(size_t width:{32,33,65,95,128,257,512}) {
        check_case(width,false,rng);
        if(__builtin_cpu_supports("avx2")) check_case(width,true,rng);
    }
    std::cout<<"Q7 tile scores and filtered exact TopK passed\n";
}
