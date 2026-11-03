/* GPU implementation of detour ranking and reverse-edge merging.
 * Algorithm reference: hipVS f96a663d, cpp/src/neighbors/detail/cagra/graph_core.cuh.
 * Keeps original FP32 data and uses the fixed hipVS CAGRA search implementation.
 */
#include "device_graph.h"
#include <cuvs/neighbors/nn_descent.h>
#include <hip/hip_runtime.h>
#include <algorithm>
#include <chrono>
#include <climits>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <vector>

namespace {
constexpr unsigned EMPTY=0xffffffffu;
constexpr int WIDTH=256, HASH=1024;
__device__ unsigned bucket(unsigned id) { return (id*2654435761u)&(HASH-1); }
__device__ unsigned insert_key(unsigned *keys, unsigned id) {
  unsigned p=bucket(id);
  for (;;) {
    unsigned old=atomicCAS(keys+p,EMPTY,id);
    if (old==EMPTY || old==id) return p;
    p=(p+1)&(HASH-1);
  }
}
__device__ unsigned find_key(const unsigned *keys, unsigned id) {
  unsigned p=bucket(id);
  while(keys[p]!=EMPTY && keys[p]!=id) p=(p+1)&(HASH-1);
  return p;
}

// Independent wavefronts compute distances from original FP32 vectors.
// Padded entries remain after every real entry; ties retain input edge order.
__global__ void sort_edges(const float *vectors, unsigned *graph, unsigned n,
                          int dim, int degree, unsigned *error) {
  __shared__ float distances[WIDTH];
  __shared__ unsigned positions[WIDTH], ids[WIDTH];
  unsigned row=blockIdx.x; int t=threadIdx.x;
  if(row>=n)return;
  ids[t]=t<degree?graph[(size_t)row*degree+t]:EMPTY;
  positions[t]=t; distances[t]=INFINITY;
  __syncthreads();
  int lane=t%warpSize, wave=t/warpSize, waves=blockDim.x/warpSize;
  for(int k=wave;k<degree;k+=waves) {
    unsigned dst=ids[k]; float dist=0;
    if(dst>=n) { if(lane==0)atomicExch(error,1u); }
    else {
      for(int d=lane;d<dim;d+=warpSize) {
        float delta=vectors[(size_t)row*dim+d]-vectors[(size_t)dst*dim+d];
        dist+=delta*delta;
      }
      for(int step=1;step<warpSize;step*=2)dist+=__shfl_xor(dist,step);
    }
    if(lane==0)distances[k]=dst<n?dist:INFINITY;
  }
  __syncthreads();
  for(int size=2;size<=WIDTH;size*=2)for(int step=size/2;step;step/=2) {
    int peer=t^step;
    if(peer>t) {
      bool greater=distances[t]>distances[peer] ||
          (distances[t]==distances[peer] && positions[t]>positions[peer]);
      bool less=distances[t]<distances[peer] ||
          (distances[t]==distances[peer] && positions[t]<positions[peer]);
      if(((t&size)==0 && greater) || ((t&size)!=0 && less)) {
        float f=distances[t];distances[t]=distances[peer];distances[peer]=f;
        unsigned p=positions[t];positions[t]=positions[peer];positions[peer]=p;
      }
    }
    __syncthreads();
  }
  if(t<degree)graph[(size_t)row*degree+t]=ids[positions[t]];
}

// Every A->D->B path is counted exactly once when rank(A,D)<rank(A,B).
// A shared hash table replaces the per-path linear search through A's row.
__global__ void detour_rank(const unsigned *graph, unsigned *ranked,
                           unsigned n,int degree,int output_degree,unsigned *error) {
  __shared__ unsigned keys[HASH], ranks[HASH], counts[WIDTH], order[WIDTH], ids[WIDTH];
  unsigned row=blockIdx.x;int t=threadIdx.x;
  if(row>=n)return;
  for(int i=t;i<HASH;i+=blockDim.x){keys[i]=EMPTY;ranks[i]=EMPTY;}
  counts[t]=0;ids[t]=t<degree?graph[(size_t)row*degree+t]:EMPTY;
  __syncthreads();
  if(t<degree && ids[t]<n) {
    unsigned slot=insert_key(keys,ids[t]);
    if(atomicMin(ranks+slot,(unsigned)t)!=EMPTY)atomicExch(error,2u);
  }
  __syncthreads();
  for(int pair=t;pair<(degree-1)*degree;pair+=blockDim.x) {
    int ad=pair/degree, db=pair%degree;unsigned d=ids[ad];
    if(d>=n)continue;
    unsigned b=graph[(size_t)d*degree+db];
    if(b>=n)continue;
    unsigned slot=find_key(keys,b);
    if(keys[slot]==b && ranks[slot]>(unsigned)ad)atomicAdd(counts+ranks[slot],1u);
  }
  __syncthreads();
  order[t]=t<degree?(min(counts[t],255u)*WIDTH+t):EMPTY;
  __syncthreads();
  for(int size=2;size<=WIDTH;size*=2)for(int step=size/2;step;step/=2) {
    int peer=t^step;
    if(peer>t && (((t&size)==0 && order[t]>order[peer]) ||
                   ((t&size)!=0 && order[t]<order[peer]))) {
      unsigned a=order[t];order[t]=order[peer];order[peer]=a;
    }
    __syncthreads();
  }
  if(t<output_degree)ranked[(size_t)row*output_degree+t]=ids[order[t]%WIDTH];
}

// Launch once per edge rank, on one stream. This preserves rank-first reverse
// selection while eliminating the fixed path's CPU column gather and transfers.
__global__ void reverse_column(const unsigned *graph,unsigned *reverse,
                               unsigned *counts,unsigned n,int degree,int column) {
  unsigned row=blockIdx.x*blockDim.x+threadIdx.x;
  if(row>=n)return;
  unsigned dst=graph[(size_t)row*degree+column];
  if(dst>=n)return;
  unsigned p=atomicAdd(counts+dst,1u);
  if(p<(unsigned)degree)reverse[(size_t)dst*degree+p]=row;
}

// Stable unique of [protected original half, reverse neighbors, original tail].
// It is equivalent to inserting reverse neighbors, in reverse order, immediately
// after the protected half while removing their previous tail occurrence.
// output may alias graph: a block reads only its own graph row, and every
// thread loads its input before the first barrier and before any output write.
__global__ void merge_reverse(const unsigned *graph,const unsigned *reverse,
                              const unsigned *counts,unsigned *output,
                              unsigned n,int degree,unsigned *error) {
  __shared__ unsigned keys[HASH], first[HASH], scan[512];
  unsigned row=blockIdx.x;int t=threadIdx.x;
  if(row>=n)return;
  for(int i=t;i<HASH;i+=blockDim.x){keys[i]=EMPTY;first[i]=EMPTY;}
  int protect=degree/2, nr=min(counts[row],(unsigned)degree);
  unsigned id=EMPTY;
  if(t<protect)id=graph[(size_t)row*degree+t];
  else if(t<protect+nr)id=reverse[(size_t)row*degree+t-protect];
  else if(t<degree+nr)id=graph[(size_t)row*degree+t-nr];
  __syncthreads();
  unsigned slot=0;
  if(id<n){slot=insert_key(keys,id);atomicMin(first+slot,(unsigned)t);}
  __syncthreads();
  scan[t]=(id<n && first[slot]==(unsigned)t)?1u:0u;
  bool keep=scan[t]!=0;
  __syncthreads();
  for(int offset=1;offset<512;offset*=2){
    unsigned v=t>=offset?scan[t-offset]:0;
    __syncthreads();scan[t]+=v;__syncthreads();
  }
  if(keep && scan[t]<=(unsigned)degree)output[(size_t)row*degree+scan[t]-1]=id;
  if(t==511 && scan[t]<(unsigned)degree)atomicExch(error,3u);
}

struct DeviceMemory {
  void *p=nullptr;
  ~DeviceMemory(){if(p)(void)hipFree(p);}
  bool release(){
    if(!p)return true;
    if(hipFree(p)!=hipSuccess)return false;
    p=nullptr;return true;
  }
  bool allocate(size_t size){return hipMalloc(&p,size)==hipSuccess;}
  template<class T>T* as(){return static_cast<T*>(p);}
};
struct NNState {
  cuvsNNDescentIndexParams_t params=nullptr;
  cuvsNNDescentIndex_t index=nullptr;
  ~NNState(){if(index)cuvsNNDescentIndexDestroy(index);if(params)cuvsNNDescentIndexParamsDestroy(params);}
};
double now(){return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();}
void trace(const char *label,double started){
  if(const char *v=getenv("OB_CUVS_BUILD_TRACE");v && *v=='1')
    fprintf(stderr,"[device_graph] %s %.3f ms\n",label,(now()-started)*1000);
}
}

extern "C" cuvsError_t sk_build_device_graph(cuvsResources_t res,DLManagedTensor *dataset,
    cuvsCagraIndex_t index,size_t degree,size_t intermediate,size_t iterations) {
  try {
    if (dataset == nullptr || index == nullptr) return CUVS_ERROR;
    const auto &ds=dataset->dl_tensor;
    if(ds.ndim!=2 || ds.device.device_type!=kDLCPU || ds.dtype.code!=kDLFloat || ds.dtype.bits!=32 || ds.dtype.lanes!=1 ||
       !ds.data || !ds.shape || ds.shape[0]<=0 || ds.shape[0]>=EMPTY || ds.shape[1]<=0 ||
       ds.shape[1]>INT_MAX || degree<32 || degree>WIDTH || intermediate<degree || intermediate>WIDTH ||
       (uint64_t)ds.shape[0]<=intermediate || ds.strides || ds.byte_offset) return CUVS_ERROR;
    unsigned n=(unsigned)ds.shape[0];int dim=(int)ds.shape[1];
    if((size_t)n>SIZE_MAX/intermediate/sizeof(unsigned) || (size_t)n>SIZE_MAX/(size_t)dim/sizeof(float))return CUVS_ERROR;
    size_t graph_bytes=(size_t)n*intermediate*sizeof(unsigned), output_bytes=(size_t)n*degree*sizeof(unsigned);
    std::vector<unsigned> host((size_t)n*intermediate);
    DLManagedTensor graph={};int64_t shape[2]={(int64_t)n,(int64_t)intermediate};
    graph.dl_tensor.data=host.data();graph.dl_tensor.ndim=2;graph.dl_tensor.shape=shape;
    graph.dl_tensor.device={kDLCPU,0};graph.dl_tensor.dtype={kDLUInt,32,1};
    NNState nn;double start=now();
    if(cuvsNNDescentIndexParamsCreate(&nn.params)!=CUVS_SUCCESS || cuvsNNDescentIndexCreate(&nn.index)!=CUVS_SUCCESS)return CUVS_ERROR;
    nn.params->metric=L2Expanded;nn.params->graph_degree=intermediate;
    nn.params->intermediate_graph_degree=intermediate*3/2;
    if(const char *v=getenv("OB_CUVS_NN_INTERNAL_DEGREE")) {
      char *end=nullptr;unsigned long size=strtoul(v,&end,10);
      if(end!=v && *end=='\0' && size>=intermediate && size<=1024)
        nn.params->intermediate_graph_degree=size;
    }
    nn.params->max_iterations=iterations;nn.params->return_distances=false;
    if(cuvsNNDescentBuild(res,nn.params,dataset,&graph,nn.index)!=CUVS_SUCCESS || cuvsStreamSync(res)!=CUVS_SUCCESS)return CUVS_ERROR;
    trace("nn_descent",start);start=now();
    DeviceMemory vectors,raw,ranked,reverse,counts,error;
    if(!vectors.allocate((size_t)n*dim*sizeof(float)) || !raw.allocate(graph_bytes) ||
       !error.allocate(sizeof(unsigned)))return CUVS_ERROR;
    if(hipMemcpy(vectors.p,ds.data,(size_t)n*dim*sizeof(float),hipMemcpyHostToDevice)!=hipSuccess ||
       hipMemcpy(raw.p,host.data(),graph_bytes,hipMemcpyHostToDevice)!=hipSuccess ||
       hipMemset(error.p,0,sizeof(unsigned))!=hipSuccess)return CUVS_ERROR;
    sort_edges<<<n,WIDTH>>>(vectors.as<float>(),raw.as<unsigned>(),n,dim,(int)intermediate,error.as<unsigned>());
    if(hipDeviceSynchronize()!=hipSuccess)return CUVS_ERROR;
    // Distance sorting is the last reader of this temporary FP32 device copy.
    // Keep only live stage buffers, rather than all graph intermediates at once.
    if(!vectors.release())return CUVS_ERROR;
    trace("fp32_sort",start);start=now();
    // Ranked output is first needed after the full FP32 copy has been freed.
    if(!ranked.allocate(output_bytes))return CUVS_ERROR;
    detour_rank<<<n,WIDTH>>>(raw.as<unsigned>(),ranked.as<unsigned>(),n,(int)intermediate,(int)degree,error.as<unsigned>());
    if(hipDeviceSynchronize()!=hipSuccess)return CUVS_ERROR;
    if(!raw.release())return CUVS_ERROR;
    trace("detour",start);start=now();
    if(!reverse.allocate(output_bytes) ||
       !counts.allocate((size_t)n*sizeof(unsigned)) ||
       hipMemset(counts.p,0,(size_t)n*sizeof(unsigned))!=hipSuccess)return CUVS_ERROR;
    for(unsigned k=0;k<degree;++k)reverse_column<<<(n+255)/256,256>>>(ranked.as<unsigned>(),reverse.as<unsigned>(),counts.as<unsigned>(),n,(int)degree,(int)k);
    merge_reverse<<<n,512>>>(ranked.as<unsigned>(),reverse.as<unsigned>(),counts.as<unsigned>(),ranked.as<unsigned>(),n,(int)degree,error.as<unsigned>());
    unsigned err=0;
    if(hipDeviceSynchronize()!=hipSuccess || hipMemcpy(&err,error.p,sizeof(err),hipMemcpyDeviceToHost)!=hipSuccess || err){
      fprintf(stderr,"[device_graph] invalid graph/error code %u\n",err);return CUVS_ERROR;
    }
    trace("reverse_merge",start);start=now();
    // Pass a host graph to make ownership unambiguous across the C API boundary.
    host.resize((size_t)n*degree);
    if(hipMemcpy(host.data(),ranked.p,output_bytes,hipMemcpyDeviceToHost)!=hipSuccess)return CUVS_ERROR;
    // The host graph owns the completed result after the synchronous copy.
    // Release refinement scratch before CAGRA allocates its persistent index.
    if(!ranked.release() || !reverse.release() || !counts.release() ||
       !error.release())return CUVS_ERROR;
    graph.dl_tensor.data=host.data();shape[1]=(int64_t)degree;
    cuvsError_t rc=cuvsCagraIndexFromArgs(res,L2Expanded,&graph,dataset,index);
    if(rc==CUVS_SUCCESS)rc=cuvsStreamSync(res);
    trace("index_attach",start);
    return rc;
  } catch(const std::exception &e){fprintf(stderr,"[device_graph] %s\n",e.what());return CUVS_ERROR;}
}
