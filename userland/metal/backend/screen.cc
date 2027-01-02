// SPDX-License-Identifier: BSD-2-Clause-Patent
// The compositor's frames on the panel, which shows one place in memory. The display driver hands a frame out as soon as the compositor wants
// it shown; naming its surface puts the copy behind the job that draws it. What is refused here, the display driver copies with the CPU.
#include "adreno.h"
#include "kernel.h"
#include "screen_rows.h"
#include "../driver/Tuning.h"
// Only this private staging image can be discarded on a CPU fallback.
// Never change the layout of an already shared IOSurface on a notify event.
#define SURFACE_COMPRESSION 1
#include "../SurfacePixels.h"
#include <mach/mach_time.h>
#include <os/log.h>
#include <cstring>

namespace adreno {

namespace {

// Diagnostic only. The screen thread waits for completion before reusing this record.
struct FrameRecord {
    ScreenRows rows;
    uint64_t start, end;
};

struct FrameStats {
    uint64_t prepare = 0, queue = 0, turn = 0, finish = 0, submitCall = 0, afterSubmit = 0;
    uint64_t wall = 0, wallPrepare = 0, wallSubmit = 0, gpu = 0;
    unsigned wallLate = 0, gpuCount = 0;
    unsigned missing = 0, early = 0, reversed = 0, future = 0;
    unsigned count = 0, invalid = 0, late = 0, queueLate = 0, turnLate = 0, half = 0;

    void sample(Device *d, const Allocation &record, uint64_t before, uint64_t submitted,
                uint64_t returned, uint64_t done, bool isHalf) {
        FrameRecord ticks;
        std::memcpy(&ticks, record.contents, sizeof ticks);
        const uint64_t start = hostTime(d, ticks.start);
        const uint64_t end = hostTime(d, ticks.end);
        mach_timebase_info_data_t tb;
        mach_timebase_info(&tb);
        auto ns = [&](uint64_t t) { return t * tb.numer / tb.denom; };
        wall += ns(done - before);
        wallPrepare += ns(submitted - before);
        wallSubmit += ns(returned - submitted);
        wallLate += ns(done - before) > 8333333;
        const uint64_t elapsed = gpuDurationNs(ticks.start, ticks.end);
        const bool plausible = elapsed && elapsed <= ns(done - submitted) + 1000;
        if (plausible) {
            gpu += elapsed;
            ++gpuCount;
        }
        if (!plausible || start < submitted || end < start || end > done) {
            ++invalid;
            if (!ticks.start || !ticks.end) ++missing;
            else if (ticks.end <= ticks.start || end < start) ++reversed;
            else if (start < submitted) ++early;
            else ++future;
        } else {
            prepare += ns(submitted - before);
            queue += ns(start - submitted);
            submitCall += ns(returned - submitted);
            // The GPU may start before submit returns.
            if (start > returned) afterSubmit += ns(start - returned);
            turn += ns(end - start);
            finish += ns(done - end);
            late += ns(done - before) > 8333333;
            queueLate += ns(start - submitted) > 8333333;
            turnLate += ns(end - start) > 8333333;
            half += isHalf;
            ++count;
        }
        if (count + invalid == 120) {
            const unsigned divisor = count ? 1000 * count : 1;
            os_log(OS_LOG_DEFAULT, "liuqin-frame n=%u invalid=%u half=%u prepare_us=%llu submit_to_start_us=%llu turn_copy_us=%llu finish_us=%llu late=%u queue_late=%u turn_late=%u submit_call_us=%llu after_submit_us=%llu missing=%u early=%u reversed=%u future=%u",
                   count, invalid, half, prepare / divisor, queue / divisor, turn / divisor,
                   finish / divisor, late, queueLate, turnLate, submitCall / divisor, afterSubmit / divisor, missing, early, reversed, future);
            os_log(OS_LOG_DEFAULT, "liuqin-wall n=120 late=%u total_us=%llu prepare_us=%llu submit_call_us=%llu gpu_n=%u turn_total_ns=%llu",
                   wallLate, wall / 120000, wallPrepare / 120000, wallSubmit / 120000, gpuCount, gpu);
            *this = {};
        }
    }
};

struct Screen {
    Device *device;
    Queue *queue;
    GpuScreen shape;
    Allocation pixels, record;
    VkImage tiled;
    VkImageView view;
    Allocation backing;
    uint32_t slot;
    bool attempted;
};

static void releaseTiled(Screen &s) {
    Device *d = s.device;
    if (s.slot) releaseSlot(d, s.slot);
    if (s.view) vkDestroyImageView(d->handle, s.view, nullptr);
    if (s.tiled) vkDestroyImage(d->handle, s.tiled, nullptr);
    if (s.backing.memory) free(d, s.backing);
    s.slot = 0;
    s.view = VK_NULL_HANDLE;
    s.tiled = VK_NULL_HANDLE;
    s.backing = {};
}

static bool makeTiled(Screen &s, const GpuFrame &frame) {
    Device *d = s.device;
    if (!canTurnTxf(d)) return false;
    const SurfacePixels layout = surfacePixels({.width=frame.width, .height=frame.height, .bytesPerElement=4,
        .compressionType=SurfaceCompressionUniversal, .planes=1, .surfaceBytes=UINT64_MAX});
    if (!layout.flagsBytesPerRow) return false;
    const VkSubresourceLayout plane = {.rowPitch=layout.bytesPerRow};
    const VkImageDrmFormatModifierExplicitCreateInfoEXT mod = {
        .sType=VK_STRUCTURE_TYPE_IMAGE_DRM_FORMAT_MODIFIER_EXPLICIT_CREATE_INFO_EXT,
        .drmFormatModifier=(5ull << 56) | 1, .drmFormatModifierPlaneCount=1, .pPlaneLayouts=&plane};
    const VkImageCreateInfo info = {.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .pNext=&mod,
        .imageType=VK_IMAGE_TYPE_2D, .format=VK_FORMAT_B8G8R8A8_UNORM, .extent={frame.width, frame.height, 1},
        .mipLevels=1, .arrayLayers=1, .samples=VK_SAMPLE_COUNT_1_BIT, .tiling=VK_IMAGE_TILING_DRM_FORMAT_MODIFIER_EXT,
        .usage=VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT};
    if (vkCreateImage(d->handle, &info, nullptr, &s.tiled) != VK_SUCCESS) return false;
    VkMemoryRequirements needs;
    vkGetImageMemoryRequirements(d->handle, s.tiled, &needs);
    if (!allocate(d, needs.size, needs.alignment, Storage::Private, &s.backing) ||
        vkBindImageMemory(d->handle, s.tiled, s.backing.memory, s.backing.offset) != VK_SUCCESS) return false;
    const VkImageViewCreateInfo view = {.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, .image=s.tiled,
        .viewType=VK_IMAGE_VIEW_TYPE_2D, .format=info.format, .subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1}};
    if (vkCreateImageView(d->handle, &view, nullptr, &s.view) != VK_SUCCESS) return false;
    s.slot = reserveTexture(d, 0);
    if (!s.slot) return false;
    writeTexture(d, s.slot, s.view, {});
    return true;
}

static void stageFrame(Screen &s, VkCommandBuffer cmd, const GpuFrame &frame, uint64_t from) {
    // The preceding submission has completed. Discard every old texel, then
    // make the transfer and compression metadata visible to the sampler.
    VkImageMemoryBarrier2 barrier = {.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2,
        .srcStageMask=VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, .srcAccessMask=VK_ACCESS_2_MEMORY_WRITE_BIT,
        .dstStageMask=VK_PIPELINE_STAGE_2_TRANSFER_BIT, .dstAccessMask=VK_ACCESS_2_TRANSFER_WRITE_BIT,
        .oldLayout=VK_IMAGE_LAYOUT_UNDEFINED, .newLayout=VK_IMAGE_LAYOUT_GENERAL,
        .srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED, .dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,
        .image=s.tiled, .subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1}};
    const VkDependencyInfo dep = {.sType=VK_STRUCTURE_TYPE_DEPENDENCY_INFO, .imageMemoryBarrierCount=1, .pImageMemoryBarriers=&barrier};
    vkCmdPipelineBarrier2(cmd, &dep);
    copy(cmd, from, s.tiled, {.bufferRowLength=frame.bytes_per_row/4,
        .imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1}, .imageExtent={frame.width,frame.height,1}});
    barrier.oldLayout = VK_IMAGE_LAYOUT_GENERAL;
    barrier.srcStageMask = VK_PIPELINE_STAGE_2_TRANSFER_BIT;
    barrier.srcAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
    barrier.dstStageMask = VK_PIPELINE_STAGE_2_COMPUTE_SHADER_BIT;
    barrier.dstAccessMask = VK_ACCESS_2_SHADER_SAMPLED_READ_BIT;
    vkCmdPipelineBarrier2(cmd, &dep);
}

bool makeScreen(Device *d, Screen *out) {
    *out = {.device = d};
    if (kernel::call(GpuMethodScreen, nullptr, 0, &out->shape, sizeof(out->shape)) != KERN_SUCCESS || !canConvert(d) ||
        importScreen(d, &out->pixels) != KERN_SUCCESS)
        return false;
    if (uint64_t(out->shape.bytes_per_row) * out->shape.height <= out->pixels.bytes &&
        allocate(d, sizeof(FrameRecord), alignof(FrameRecord), Storage::Shared, &out->record)) {
        if ((out->queue = makeQueue(d)))
            return true;
        free(d, out->record);
    }
    free(d, out->pixels);
    return false;
}

// Only a full frame on its side is turned.
bool fits(const Screen &screen, const GpuFrame &frame) {
    const uint32_t pixel = frame.format == GpuFrameBgra ? 4 : 8;
    return (frame.format == GpuFrameBgra || frame.format == GpuFrameHalfLinear || frame.format == GpuFrameHalfEncoded) &&
           frame.width == screen.shape.height && frame.height == screen.shape.width && frame.width % screenBlock == 0 &&
           frame.height % screenBlock == 0 && frame.bytes_per_row / pixel >= frame.width && frame.bytes_per_row % 4 == 0;
}

bool show(Screen &screen, const GpuFrame &frame, FrameStats &stats) {
    const uint64_t before = mach_absolute_time();
    uint64_t submitted = 0, returned = 0;
    Device *d = screen.device;
    Allocation pixels;
    if (!fits(screen, frame) || importFrame(d, frame.sequence, &pixels) != KERN_SUCCESS)
        return false;
    uint64_t value = 0;
    VkCommandBuffer commands = VK_NULL_HANDLE;
    if (uint64_t(frame.bytes_per_row) * frame.height <= pixels.bytes)
        commands = begin(d, VK_COMMAND_BUFFER_LEVEL_PRIMARY, nullptr);
    if (commands) {
        const bool requested = frame.format == GpuFrameBgra && frame.width == 2880 && frame.height == 1800 &&
            (liuqin::tuningFlags() & liuqin::kFlagTiledTurn);
        if (requested && !screen.attempted) {
            screen.attempted = true;
            if (!makeTiled(screen, frame)) releaseTiled(screen);
            stats = {};
            os_log(OS_LOG_DEFAULT, "liuqin-turn ubwc_stage=%u", unsigned(screen.slot != 0));
        } else if (!requested && screen.attempted) {
            releaseTiled(screen);
            screen.attempted = false;
            stats = {};
            os_log(OS_LOG_DEFAULT, "liuqin-turn ubwc_stage=0");
        }
        // The job before was waited for, so nothing reads the record.
        auto *record = static_cast<FrameRecord *>(screen.record.contents);
        record->start = record->end = 0;
        record->rows = {
            .frame = pixels.address,
            .screen = screen.pixels.address,
            .frameBytesPerRow = frame.bytes_per_row,
            .screenBytesPerRow = screen.shape.bytes_per_row,
            .width = screen.shape.width,
            .half = frame.format != GpuFrameBgra,
            .linear = frame.format == GpuFrameHalfLinear,
            .texture = screen.slot,
        };
        writeTimestamp(commands, screen.record.address + offsetof(FrameRecord, start), false);
        if (screen.slot) stageFrame(screen, commands, frame, pixels.address);
        convert(d, commands, screen.slot ? Conversion::TurnTxf : Conversion::Turn, screen.record.address,
                screen.shape.width / screenBlock, screen.shape.height / screenBlock);
        writeTimestamp(commands, screen.record.address + offsetof(FrameRecord, end), true);
        const SurfaceUse use = {pixels.memory, false};
        if (vkEndCommandBuffer(commands) == VK_SUCCESS) {
            submitted = mach_absolute_time();
            value = submit(d, screen.queue, {&commands, 1}, {&use, 1}, {}, {});
            returned = mach_absolute_time();
        }
    }
    const bool shown = value && wait(d, screen.queue, value, UINT64_MAX) && newestFault(screen.queue) < value;
    if (commands)
        recycle(d, commands);
    free(d, pixels);
    if (shown)
        stats.sample(d, screen.record, before, submitted, returned, mach_absolute_time(), frame.format != GpuFrameBgra);
    return shown;
}

}  // namespace

void showFrames(Device *d) {
    Screen screen;
    FrameStats stats;
    if (!makeScreen(d, &screen))
        return;
    while (!lost(d)) {
        GpuFrame frame;
        const kern_return_t result = kernel::call(GpuMethodFrameWait, GpuFrameWait{1000}, &frame);
        if (result == kIOReturnTimeout)
            continue;
        if (result != KERN_SUCCESS)
            break;
        const kern_return_t status = show(screen, frame, stats) ? KERN_SUCCESS : kIOReturnError;
        kernel::call(GpuMethodFrameDone, GpuFrameDone{.sequence = frame.sequence, .status = uint32_t(status)});
    }
    kernel::call(GpuMethodFrameDone, GpuFrameDone{});  // no more from here
    releaseTiled(screen);
    freeQueue(d, screen.queue);
    free(d, screen.record);
    free(d, screen.pixels);
}

}  // namespace adreno
