#pragma once
#include <cuvs/core/c_api.h>
#include <cuvs/neighbors/cagra.h>
#include <dlpack/dlpack.h>
#ifdef __cplusplus
extern "C" {
#endif
/* Fixed-library NN-Descent and CAGRA search, device-resident graph refinement. */
cuvsError_t sk_build_device_graph(cuvsResources_t resources, DLManagedTensor *dataset,
                                 cuvsCagraIndex_t index, size_t degree,
                                 size_t intermediate_degree, size_t iterations);
#ifdef __cplusplus
}
#endif
