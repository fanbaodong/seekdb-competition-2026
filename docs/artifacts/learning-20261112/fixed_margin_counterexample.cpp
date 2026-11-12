#include "engine.cpp"
#include <iomanip>
#include <iostream>
int main(){
#if defined(__GNUC__) && defined(__x86_64__)
 if(!__builtin_cpu_supports("avx2"))return 77;
 std::vector<float> q(4096,0),a(4096,0),b(4096,0);a[0]=1;
 for(size_t i=16;i<a.size();i+=16)a[i]=std::nextafter(std::ldexp(1.0f,-12),INFINITY);
 const double exact=mvdb::squared_distance(reinterpret_cast<const char*>(a.data()),q);
 b[0]=static_cast<float>(std::sqrt(exact*(1+1e-6)));
 const double threshold=mvdb::squared_distance(reinterpret_cast<const char*>(b.data()),q);
 const double rough=mvdb::distance_screen_avx2(reinterpret_cast<const char*>(a.data()),q);
 const double production_bound=threshold*(1+8.0*(a.size()+4)*std::numeric_limits<float>::epsilon())+16.0*a.size()*std::numeric_limits<float>::min();
 if(!(exact<threshold&&rough>threshold*(1+1e-5)&&rough<=production_bound))return 1;
 std::cout<<std::setprecision(17)<<"{\"dimension\":4096,\"candidate_exact_squared\":"<<exact<<",\"heap_worst_exact_squared\":"<<threshold<<",\"candidate_float_squared\":"<<rough<<",\"fixed_1e_5_would_reject_true_winner\":true,\"production_would_recompute\":true,\"heap_vector_first\":"<<b[0]<<",\"candidate_small_coordinate\":"<<a[16]<<"}\n";
#endif
}
