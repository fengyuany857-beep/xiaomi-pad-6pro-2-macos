/* SPDX-License-Identifier: MIT */
#ifndef GPU_RING_DEPTH_H
#define GPU_RING_DEPTH_H
#include <stdint.h>

enum : unsigned {GpuDefaultRingDepth=2,GpuMaxRingDepth=4};

/* Keep boot-argument parsing policy pure so host tests cover every fallback. */
constexpr unsigned gpuRingDepthFromBootArg(bool present,uint32_t requested) noexcept
{
    return present && requested>=1u && requested<=GpuMaxRingDepth ? requested : GpuDefaultRingDepth;
}
#endif
