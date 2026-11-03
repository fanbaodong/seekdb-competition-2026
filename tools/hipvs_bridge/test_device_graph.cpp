// Stage-by-stage comparison with a CPU reference, not just search hit counts.
#include "device_graph.cpp"
#include <cassert>
#include <numeric>
#include <random>
#include <unordered_set>

static void check(unsigned n,int dim,int degree,int out) {
  std::mt19937 rng(20261103+degree+dim);
  std::vector<float> vectors((size_t)n*dim);
  for(float &v:vectors)v=(float)((int)(rng()%31)-15);
  std::vector<unsigned> raw((size_t)n*degree),cpu=raw, choices(n), expected((size_t)n*out);
  std::iota(choices.begin(),choices.end(),0u);
  for(unsigned row=0;row<n;++row) {
    std::shuffle(choices.begin(),choices.end(),rng);
    unsigned k=0;
    for(unsigned id:choices)if(id!=row && k<(unsigned)degree)raw[(size_t)row*degree+k++]=id;
  }
  cpu=raw;
  auto distance=[&](unsigned row,unsigned dst){
    double d=0;for(int k=0;k<dim;++k){double x=(double)vectors[(size_t)row*dim+k]-vectors[(size_t)dst*dim+k];d+=x*x;}return d;
  };
  for(unsigned row=0;row<n;++row)std::stable_sort(cpu.begin()+(size_t)row*degree,cpu.begin()+(size_t)(row+1)*degree,
    [&](unsigned a,unsigned b){return distance(row,a)<distance(row,b);});
  DeviceMemory dv,dg,dr,drev,dc,dm,de;
  assert(dv.allocate(vectors.size()*sizeof(float)) && dg.allocate(raw.size()*sizeof(unsigned)) &&
    dr.allocate(expected.size()*sizeof(unsigned)) && drev.allocate(expected.size()*sizeof(unsigned)) &&
    dc.allocate(n*sizeof(unsigned)) && dm.allocate(expected.size()*sizeof(unsigned)) && de.allocate(sizeof(unsigned)));
  assert(hipMemcpy(dv.p,vectors.data(),vectors.size()*sizeof(float),hipMemcpyHostToDevice)==hipSuccess);
  assert(hipMemcpy(dg.p,raw.data(),raw.size()*sizeof(unsigned),hipMemcpyHostToDevice)==hipSuccess);
  assert(hipMemset(de.p,0,sizeof(unsigned))==hipSuccess);
  sort_edges<<<n,256>>>(dv.as<float>(),dg.as<unsigned>(),n,dim,degree,de.as<unsigned>());
  assert(hipDeviceSynchronize()==hipSuccess);
  assert(hipMemcpy(raw.data(),dg.p,raw.size()*sizeof(unsigned),hipMemcpyDeviceToHost)==hipSuccess);
  assert(raw==cpu);
  std::vector<std::unordered_set<unsigned>> neighbors(n);
  for(unsigned row=0;row<n;++row)neighbors[row].insert(raw.begin()+(size_t)row*degree,raw.begin()+(size_t)(row+1)*degree);
  for(unsigned row=0;row<n;++row){
    std::vector<unsigned> count(degree,0),order(degree);std::iota(order.begin(),order.end(),0u);
    for(int ab=0;ab<degree;++ab)for(int ad=0;ad<ab;++ad)
      count[ab]+=neighbors[raw[(size_t)row*degree+ad]].count(raw[(size_t)row*degree+ab]);
    std::stable_sort(order.begin(),order.end(),[&](unsigned a,unsigned b){return std::min(count[a],255u)<std::min(count[b],255u);});
    for(int k=0;k<out;++k)expected[(size_t)row*out+k]=raw[(size_t)row*degree+order[k]];
  }
  detour_rank<<<n,256>>>(dg.as<unsigned>(),dr.as<unsigned>(),n,degree,out,de.as<unsigned>());
  assert(hipDeviceSynchronize()==hipSuccess);
  std::vector<unsigned> ranked(expected.size());
  assert(hipMemcpy(ranked.data(),dr.p,ranked.size()*sizeof(unsigned),hipMemcpyDeviceToHost)==hipSuccess);
  assert(ranked==expected);
  assert(hipMemset(dc.p,0,n*sizeof(unsigned))==hipSuccess);
  for(int k=0;k<out;++k)reverse_column<<<(n+255)/256,256>>>(dr.as<unsigned>(),drev.as<unsigned>(),dc.as<unsigned>(),n,out,k);
  merge_reverse<<<n,512>>>(dr.as<unsigned>(),drev.as<unsigned>(),dc.as<unsigned>(),dm.as<unsigned>(),n,out,de.as<unsigned>());
  assert(hipDeviceSynchronize()==hipSuccess);
  std::vector<unsigned> rev(expected.size()),counts(n),merged(expected.size()),indegree(n,0);
  assert(hipMemcpy(rev.data(),drev.p,rev.size()*sizeof(unsigned),hipMemcpyDeviceToHost)==hipSuccess);
  assert(hipMemcpy(counts.data(),dc.p,n*sizeof(unsigned),hipMemcpyDeviceToHost)==hipSuccess);
  assert(hipMemcpy(merged.data(),dm.p,merged.size()*sizeof(unsigned),hipMemcpyDeviceToHost)==hipSuccess);
  for(unsigned dst:ranked)++indegree[dst];assert(counts==indegree);
  for(unsigned row=0;row<n;++row){
    int prev=-1;
    for(unsigned k=0;k<std::min(counts[row],(unsigned)out);++k){
      unsigned src=rev[(size_t)row*out+k];assert(src<n);
      auto first=ranked.begin()+(size_t)src*out;
      int rank=(int)(std::find(first,first+out,row)-first);assert(rank<out && rank>=prev);prev=rank;
    }
    auto first=expected.begin()+(size_t)row*out;
    for(unsigned k=std::min(counts[row],(unsigned)out);k>0;--k){
      unsigned id=rev[(size_t)row*out+k-1];auto pos=std::find(first,first+out,id);
      if(pos<first+out/2)continue;
      if(pos==first+out)--pos;
      std::move_backward(first+out/2,pos,pos+1);first[out/2]=id;
    }
    std::unordered_set<unsigned> unique(merged.begin()+(size_t)row*out,merged.begin()+(size_t)(row+1)*out);
    assert(unique.size()==(size_t)out);
  }
  assert(expected==merged);
  // Production reuses the ranked graph buffer. Compare every edge with both
  // the out-of-place kernel and the independent CPU insertion reference.
  merge_reverse<<<n,512>>>(dr.as<unsigned>(),drev.as<unsigned>(),dc.as<unsigned>(),dr.as<unsigned>(),n,out,de.as<unsigned>());
  assert(hipDeviceSynchronize()==hipSuccess);
  std::vector<unsigned> in_place(expected.size());
  assert(hipMemcpy(in_place.data(),dr.p,in_place.size()*sizeof(unsigned),hipMemcpyDeviceToHost)==hipSuccess);
  assert(in_place==merged && in_place==expected);
  unsigned err=0;assert(hipMemcpy(&err,de.p,sizeof(err),hipMemcpyDeviceToHost)==hipSuccess);assert(!err);
  printf("PASS stages n=%u dim=%d intermediate=%d degree=%d\n",n,dim,degree,out);
}
int main(){
  // Reject malformed tensors before touching the resource or device.
  assert(sk_build_device_graph(0,nullptr,nullptr,192,192,20)==CUVS_ERROR);
  cuvsCagraIndex_t empty_index=nullptr;
  assert(cuvsCagraIndexCreate(&empty_index)==CUVS_SUCCESS);
  DLManagedTensor malformed={};
  assert(sk_build_device_graph(0,&malformed,empty_index,192,192,20)==CUVS_ERROR);
  float scalar=0;int64_t invalid_shape[2]={0,128};
  malformed.dl_tensor.data=&scalar;malformed.dl_tensor.ndim=2;
  malformed.dl_tensor.device={kDLCPU,0};malformed.dl_tensor.dtype={kDLFloat,32,1};
  malformed.dl_tensor.shape=invalid_shape;
  assert(sk_build_device_graph(0,&malformed,empty_index,192,192,20)==CUVS_ERROR);
  invalid_shape[0]=257;malformed.dl_tensor.dtype.bits=16;
  assert(sk_build_device_graph(0,&malformed,empty_index,192,192,20)==CUVS_ERROR);
  assert(cuvsCagraIndexDestroy(empty_index)==CUVS_SUCCESS);
  for(auto pair:std::vector<std::pair<int,int>>{{32,32},{63,32},{128,64},{192,192},{256,192},{256,256}})
    check(1031,37,pair.first,pair.second);
  check(521,128,192,192);check(521,256,192,192);
  puts("PASS device graph stage references");
}
