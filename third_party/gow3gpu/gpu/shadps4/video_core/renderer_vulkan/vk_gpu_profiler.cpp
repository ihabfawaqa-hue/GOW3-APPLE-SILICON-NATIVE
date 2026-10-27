// SPDX-License-Identifier: GPL-2.0-or-later

#include <algorithm>
#include <cstdlib>

#include "video_core/renderer_vulkan/vk_gpu_profiler.h"
#include "video_core/renderer_vulkan/vk_instance.h"
#include "video_core/renderer_vulkan/vk_scheduler.h"

namespace Vulkan {

void GpuProfiler::Init(const Instance& instance, Scheduler& scheduler) {
    const char* env = std::getenv("GOW3_GPU_PROFILE");
    if (!env || env[0] != '1' || instance_ptr) {
        return;
    }
    const auto queue_families = instance.GetPhysicalDevice().getQueueFamilyProperties();
    const u32 queue_family = instance.GetGraphicsQueueFamilyIndex();
    if (queue_family >= queue_families.size() ||
        queue_families[queue_family].timestampValidBits == 0 ||
        !instance.GetPhysicalDevice().getProperties().limits.timestampComputeAndGraphics) {
        std::printf("GPU profile: unavailable (graphics queue has no timestamp support)\n");
        return;
    }
    instance_ptr = new GpuProfiler(instance, scheduler);
}

GpuProfiler::GpuProfiler(const Instance& instance, Scheduler& scheduler_)
    : device{instance.GetDevice()}, scheduler{scheduler_} {
    recording.fill(true);
    const vk::QueryPoolCreateInfo info = {
        .queryType = vk::QueryType::eTimestamp,
        .queryCount = NumSlices * SliceQueries,
    };
    pool = Check<"create timestamp query pool">(device.createQueryPoolUnique(info));
    device.resetQueryPool(*pool, 0, NumSlices * SliceQueries);
    period_ns = instance.GetPhysicalDevice().getProperties().limits.timestampPeriod;
    for (u32 i = 0; i < NumSlices; ++i) {
        keys[i].reserve(SliceQueries);
        segment_draws[i].reserve(SliceQueries);
    }
    std::printf("GPU profile: on (timestamp period %.2f ns, %u valid bits)\n", period_ns,
                instance.GetPhysicalDevice().getQueueFamilyProperties()[
                    instance.GetGraphicsQueueFamilyIndex()].timestampValidBits);
}

void GpuProfiler::WriteTimestamp(u64 key) {
    current = key;
    if (!recording[slice]) {
        return;
    }
    if (used[slice] + 1 >= SliceQueries) {
        return; // the frame's slice is full: the rest of the frame goes to the last label
    }
    // Outside render passes: radv_CmdWriteTimestamp2 crashed inside some. Marks sit where a
    // pass, dispatch or submission ends anyway.
    scheduler.EndRendering();
    const u32 query = slice * SliceQueries + used[slice]++;
    keys[slice].push_back(key);
    segment_draws[slice].push_back(0);
    scheduler.Record([pool = *pool, query](vk::CommandBuffer cmdbuf) {
        cmdbuf.writeTimestamp2(vk::PipelineStageFlagBits2::eAllCommands, pool, query);
    });
}

void GpuProfiler::NoteDraw() {
    if (!recording[slice]) {
        return;
    }
    if (keys[slice].empty() || keys[slice].back() != current) {
        ++unattributed_draws;
        return;
    }
    ++segment_draws[slice].back();
}

void GpuProfiler::BeginFrame() {
    // Close the frame: one more timestamp without a label.
    if (recording[slice] && used[slice] > 0 && used[slice] < SliceQueries) {
        scheduler.EndRendering();
        const u32 query = slice * SliceQueries + used[slice]++;
        scheduler.Record([pool = *pool, query](vk::CommandBuffer cmdbuf) {
            cmdbuf.writeTimestamp2(vk::PipelineStageFlagBits2::eAllCommands, pool, query);
        });
        pending[slice] = true;
    }
    slice = (slice + 1) % NumSlices;
    // The oldest slice: its frame was submitted four frames ago.
    if (pending[slice]) {
        if (!Collect(slice)) {
            // Never block the render thread waiting for timestamp queries. Keep the
            // query range untouched and skip profiling this slice until it is ready.
            recording[slice] = false;
            ++skipped_slices;
            Print();
            return;
        }
        pending[slice] = false;
    }
    if (used[slice]) {
        device.resetQueryPool(*pool, slice * SliceQueries, used[slice]);
    }
    used[slice] = 0;
    keys[slice].clear();
    segment_draws[slice].clear();
    pending[slice] = false;
    recording[slice] = true;
    Print();
}

bool GpuProfiler::Collect(u32 which) {
    const u32 count = used[which];
    struct QueryResult {
        u64 value;
        u64 available;
    };
    static_assert(sizeof(QueryResult) == 2 * sizeof(u64));
    std::vector<QueryResult> results(count);
    const auto result = device.getQueryPoolResults(
        *pool, which * SliceQueries, count, count * sizeof(QueryResult), results.data(),
        sizeof(QueryResult), vk::QueryResultFlagBits::e64 |
                                 vk::QueryResultFlagBits::eWithAvailability);
    if (result == vk::Result::eNotReady) {
        return false;
    }
    if (result != vk::Result::eSuccess) {
        std::fprintf(stderr, "GPU profile: query collection failed (%s)\n",
                     vk::to_string(result).c_str());
        return false;
    }
    if (std::ranges::any_of(results, [](const QueryResult& query) {
            return query.available == 0;
        })) {
        return false;
    }
    for (u32 i = 0; i + 1 < count; ++i) {
        if (results[i].value == 0 || results[i + 1].value == 0 ||
            results[i + 1].value < results[i].value) {
            ++invalid_segments;
            continue;
        }
        const double ms = double(results[i + 1].value - results[i].value) * period_ns / 1e6;
        // A single bad Metal timestamp (often zero when an encoder stage did not
        // produce a counter) must not dominate the per-frame report.
        if (ms > 1000.0) {
            ++invalid_segments;
            continue;
        }
        auto& total = totals[keys[which][i]];
        total.ms += ms;
        ++total.segments;
        total.draws += segment_draws[which][i];
    }
    ++frames;
    return true;
}

void GpuProfiler::Print() {
    const auto now = std::chrono::steady_clock::now();
    if (now - window < std::chrono::seconds(5) || frames == 0) {
        return;
    }
    window = now;
    std::vector<std::pair<u64, Total>> sorted(totals.begin(), totals.end());
    std::ranges::sort(sorted, [](const auto& a, const auto& b) { return a.second.ms > b.second.ms; });
    double sum = 0;
    for (const auto& [key, total] : sorted) {
        sum += total.ms;
    }
    std::printf("GPU profile: %.2f ms/frame over %llu frames, %zu labels\n", sum / frames,
                static_cast<unsigned long long>(frames), sorted.size());
    if (skipped_slices) {
        std::printf("GPU profile: skipped %llu incomplete query slices (no GPU wait)\n",
                    static_cast<unsigned long long>(skipped_slices));
        skipped_slices = 0;
    }
    if (invalid_segments) {
        std::printf("GPU profile: dropped %llu invalid timestamp segments\n",
                    static_cast<unsigned long long>(invalid_segments));
        invalid_segments = 0;
    }
    if (unattributed_draws) {
        std::printf("GPU profile: %llu draw commands lacked a timestamp segment\n",
                    static_cast<unsigned long long>(unattributed_draws));
        unattributed_draws = 0;
    }
    for (size_t i = 0; i < std::min<size_t>(sorted.size(), 30); ++i) {
        const auto& [key, total] = sorted[i];
        std::printf("  %6.3f ms/frame %5.1f segments/frame %6.1f draw-commands/frame  %s\n",
                    total.ms / frames, double(total.segments) / frames,
                    double(total.draws) / frames, described[key].c_str());
    }
    totals.clear();
    frames = 0;
}

} // namespace Vulkan
