// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "Recording.h"
#import "Events.h"

#include <algorithm>
#include <cstring>
#include <cstdlib>
#include <os/log.h>
#include <mach/mach_time.h>

NSError *commandBufferError(MTLCommandBufferError code, NSString *text) {
    return [NSError errorWithDomain:MTLCommandBufferErrorDomain code:code userInfo:@{NSLocalizedDescriptionKey: text}];
}

Recording::Recording(AdrenoDevice *device) : device(device) { upkeep.begin(device); }

VkCommandBuffer Recording::commands() {
    if (_segments.empty() || !_segments.back().signals.empty()) _segments.emplace_back();
    VkCommandBuffer &commands = _segments.back().commands;
    if (commands) return commands;
    commands = adreno::begin(device->_gpu, VK_COMMAND_BUFFER_LEVEL_PRIMARY, nullptr);
    upkeep.retain(commands);
    if (!_times.contents) {
        _times = upkeep.allocate(sizeof(Times));
        adreno::writeTimestamp(commands, _times.address, false);
    }
    return commands;
}

void Recording::failWith(NSError *error) {
    logRefusal(error.localizedDescription);
    os_unfair_lock_lock(&_lock);
    _failure = _failure ?: error;
    os_unfair_lock_unlock(&_lock);
}
void Recording::fail(NSString *reason) { failWith(commandBufferError(MTLCommandBufferErrorInvalidResource, reason)); }
void Recording::failWithoutMemoryFor(NSString *what) {
    const bool lost = adreno::lost(device->_gpu);      // which gives nobody memory
    failWith(commandBufferError(lost ? MTLCommandBufferErrorDeviceRemoved : MTLCommandBufferErrorOutOfMemory,
                                [@"out of memory for " stringByAppendingString:what]));
}

void Recording::use(AdrenoResidencySet *set) {
    if (!set) return;                                  // see Submissions::add
    os_unfair_lock_lock(&_lock);
    _residencySets.push_back(set);
    os_unfair_lock_unlock(&_lock);
}

void Recording::waitForEvent(AdrenoEvent *event, uint64_t value) {
    if (_segments.empty() || _segments.back().commands || !_segments.back().signals.empty()) _segments.emplace_back();
    _segments.back().waits.push_back({event->_event, value});
    upkeep.retain(event);
}
void Recording::waitBeforeAll(AdrenoEvent *event, uint64_t value) {
    if (_segments.empty()) _segments.emplace_back();
    _segments.front().waits.push_back({event->_event, value});
    upkeep.retain(event);
}
void Recording::signalEvent(AdrenoEvent *event, uint64_t value) {
    if (_segments.empty()) _segments.emplace_back();
    _segments.back().signals.push_back({event->_event, value});
    upkeep.retain(event);
}

void Recording::updateFence(AdrenoFence *fence, Units after) {
    const auto known = std::ranges::find(_updatedFences, fence, &std::pair<AdrenoFence *, Units>::first);
    if (known == _updatedFences.end()) _updatedFences.push_back({fence, after});
    else known->second |= after;
}
void Recording::waitForFence(AdrenoFence *fence, Units before) {
    for (const auto &[updated, by] : _updatedFences)
        if (updated == fence) hazards.wait(by, before);
}

void Recording::close() {
    VkCommandBuffer last = VK_NULL_HANDLE;
    for (const Segment &segment : _segments)
        if (segment.commands) last = segment.commands;
    if (last) adreno::writeTimestamp(last, _times.address + offsetof(Times, end), true);
    else if (_segments.empty()) _segments.emplace_back();
    // What later command buffers find in memory is what this one left there, so no hazard reaches from one into the next.
    Barrier everything;
    everything.add(everyUnit, everyUnit);
    for (const Segment &segment : _segments) {
        if (!segment.commands) continue;
        record(segment.commands, everything);
        if (vkEndCommandBuffer(segment.commands) != VK_SUCCESS) failWithoutMemoryFor(@"commands");
    }
    if (upkeep.lacksMemory()) failWithoutMemoryFor(@"arguments");
    hazards.forEach([&](AdrenoMemory *memory, bool) { if (memory->_givenUp) failWithoutMemoryFor(@"a resource that was purgeable"); });
    // From here until it is done, and no longer, or their owners would find no surface free for the next frame.
    hazards.forEach([](AdrenoMemory *memory, bool) { if (memory->_surface) IOSurfaceIncrementUseCount(memory->_surface); });
}

// Per completion thread. No extra GPU commands or waits.
static void measureComposition(const Recording &recording, uint64_t ns) {
    static const bool compositor = std::strcmp(getprogname(), "WindowServer") == 0;
    if (!compositor) return;
    struct Sample {
        uint64_t us = 0, pixels = 0, savedBytes = 0;
        unsigned skipped = 0, partial = 0;
        unsigned loads = 0, clears = 0, stores = 0;
        uint64_t trimmed = 0, blend = 0, fetch = 0;
        unsigned reused = 0, draws = 0;
        unsigned count = 0, late = 0, passes = 0, full = 0, copies = 0, conversions = 0;
    };
    static thread_local Sample sample;
    sample.us += ns / 1000;
    sample.late += ns > 8333333;
    sample.pixels += recording.renderPixels;
    sample.passes += recording.passCount;
    sample.full += recording.fullPasses;
    sample.trimmed += recording.trimmedPixels;
    sample.reused += recording.reusedStates;
    sample.draws += recording.drawGroups;
    sample.blend += recording.blendPixels;
    sample.fetch += recording.fetchPixels;
    sample.loads += recording.loads;
    sample.clears += recording.clears;
    sample.stores += recording.stores;
    sample.copies += recording.copiedTargets;
    sample.skipped += recording.skippedLoads;
    sample.partial += recording.partialCopies;
    sample.savedBytes += recording.savedBytes;
    sample.conversions += recording.conversions;
    if (++sample.count == 120) {
        os_log(OS_LOG_DEFAULT, "liuqin-compose n=120 avg_us=%llu late=%u passes=%u full=%u area_kpx=%llu copied_targets=%u conversions=%u skipped=%u partial=%u saved_kib=%llu trimmed_px=%llu loads=%u clears=%u stores=%u",
               sample.us / 120, sample.late, sample.passes, sample.full, sample.pixels / 1000,
               sample.copies, sample.conversions, sample.skipped, sample.partial, sample.savedBytes / 1024,
               sample.trimmed, sample.loads, sample.clears, sample.stores);
        os_log(OS_LOG_DEFAULT, "liuqin-draw n=120 groups=%u reused_states=%u blend_bounds_kpx=%llu fetch_bounds_kpx=%llu",
               sample.draws, sample.reused, sample.blend / 1000, sample.fetch / 1000);
        sample = {};
    }
}

Recording::Times Recording::finish(bool ran) {
    const uint64_t now = mach_absolute_time();
    Times times = {now, now};
    if (ran && !_failure && _times.contents) {
        Times ticks;
        memcpy(&ticks, _times.contents, sizeof ticks);
        times = {adreno::hostTime(device->_gpu, ticks.start), adreno::hostTime(device->_gpu, ticks.end)};
        // The two GPU writes share a counter even while the wake clock offset is stale.
        if (const uint64_t ns = adreno::gpuDurationNs(ticks.start, ticks.end))
            measureComposition(*this, ns);
    }
    // A client may keep the command buffer long after; what it used is free from here on.
    hazards.forEach([](AdrenoMemory *memory, bool) { if (memory->_surface) IOSurfaceDecrementUseCount(memory->_surface); });
    upkeep.release();
    hazards.clear();
    _segments.clear();
    _updatedFences.clear();
    _residencySets.clear();
    _times = {};
    return times;
}
