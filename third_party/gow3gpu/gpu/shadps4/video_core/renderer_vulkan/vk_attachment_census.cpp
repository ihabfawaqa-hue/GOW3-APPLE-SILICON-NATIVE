// SPDX-License-Identifier: GPL-2.0-or-later

#include <array>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <numeric>
#include <unordered_map>

#include "video_core/renderer_vulkan/vk_attachment_census.h"
#include "video_core/renderer_vulkan/vk_scheduler.h"

namespace Vulkan::AttachCensus {
namespace {

struct ViewInfo {
    u64 uid;
    bool depth;
    bool proxy;
    u64 sample_pixels;
};

struct ImageState {
    bool pending{};
    bool depth{};
    bool proxy{};
    u64 sample_pixels{};
};

enum Outcome : u32 { Read, Cleared, Resumed, Destroyed, Other, NumOutcomes };

struct Bucket {
    u64 stores{};
    u64 store_px{};
    std::array<u64, NumOutcomes> count{};
    std::array<u64, NumOutcomes> px{};
    u64 cold_loads{}; ///< a pass loaded an image no pass had stored since it was last touched
};

std::mutex census_mutex;
std::unordered_map<u64, ViewInfo> views;
std::unordered_map<u64, ImageState> images;
std::array<Bucket, 4> buckets; // [depth * 2 + proxy]
std::chrono::steady_clock::time_point last_report;
u64 passes;

size_t BucketIndex(const ImageState& s) {
    return (s.depth ? 2 : 0) + (s.proxy ? 1 : 0);
}

Bucket& BucketFor(const ImageState& s) {
    return buckets[BucketIndex(s)];
}

void Resolve(ImageState& s, Outcome outcome) {
    if (!s.pending) {
        return;
    }
    auto& b = BucketFor(s);
    ++b.count[outcome];
    b.px[outcome] += s.sample_pixels;
    s.pending = false;
}

u64 ViewKey(vk::ImageView view) {
    return reinterpret_cast<u64>(static_cast<VkImageView>(view));
}

bool IsAttachmentLayout(vk::ImageLayout layout) {
    switch (layout) {
    case vk::ImageLayout::eColorAttachmentOptimal:
    case vk::ImageLayout::eDepthStencilAttachmentOptimal:
    case vk::ImageLayout::eDepthAttachmentOptimal:
    case vk::ImageLayout::eStencilAttachmentOptimal:
    case vk::ImageLayout::eDepthAttachmentStencilReadOnlyOptimal:
    case vk::ImageLayout::eDepthReadOnlyStencilAttachmentOptimal:
    case vk::ImageLayout::eAttachmentOptimal:
        return true;
    default:
        return false;
    }
}

void Report() {
    static constexpr const char* names[4] = {"color", "color proxy", "depth", "depth proxy"};
    static constexpr const char* outcome_names[NumOutcomes] = {"read", "cleared", "resumed",
                                                               "destroyed", "other"};
    std::fprintf(stderr, "[attach-census] %llu passes in 10 s\n",
                 static_cast<unsigned long long>(passes));
    std::array<u64, 4> pending{};
    for (const auto& [uid, state] : images) {
        if (state.pending) {
            ++pending[BucketIndex(state)];
        }
    }
    for (size_t i = 0; i < buckets.size(); ++i) {
        auto& b = buckets[i];
        const u64 resolved = std::accumulate(b.count.begin(), b.count.end(), u64{0});
        const u64 resolved_px = std::accumulate(b.px.begin(), b.px.end(), u64{0});
        if (!b.stores && !resolved && !b.cold_loads && !pending[i]) {
            continue;
        }
        std::string line;
        char text[96];
        for (u32 o = 0; o < NumOutcomes; ++o) {
            std::snprintf(text, sizeof(text), " %s %llu (%.0f%%; px %.0f%%)", outcome_names[o],
                          static_cast<unsigned long long>(b.count[o]),
                          resolved ? 100.0 * double(b.count[o]) / double(resolved) : 0.0,
                          resolved_px ? 100.0 * double(b.px[o]) / double(resolved_px) : 0.0);
            line += text;
        }
        std::fprintf(stderr,
                     "[attach-census]   %-11s stores %llu (%.1f Mpx*samples); resolved %llu:%s; "
                     "pending %llu; untracked loads %llu\n",
                     names[i], static_cast<unsigned long long>(b.stores), double(b.store_px) / 1e6,
                     static_cast<unsigned long long>(resolved), line.c_str(),
                     static_cast<unsigned long long>(pending[i]),
                     static_cast<unsigned long long>(b.cold_loads));
        b = {};
    }
    passes = 0;
}

void MaybeReport() {
    const auto now = std::chrono::steady_clock::now();
    if (last_report == std::chrono::steady_clock::time_point{}) {
        last_report = now;
        return;
    }
    if (now - last_report >= std::chrono::seconds(10)) {
        last_report = now;
        Report();
    }
}

} // namespace

bool Enabled() {
    static const bool enabled = [] {
        const char* value = std::getenv("GOW3_ATTACH_CENSUS");
        return value && value[0] == '1';
    }();
    return enabled;
}

void Register(vk::ImageView view, u64 image_uid, bool depth, bool proxy, u64 sample_pixels) {
    std::scoped_lock lock{census_mutex};
    views[ViewKey(view)] = ViewInfo{image_uid, depth, proxy, sample_pixels};
}

void PassBegin(const RenderState& state) {
    std::scoped_lock lock{census_mutex};
    const auto visit = [&](vk::ImageView view, bool clears) {
        const auto v = views.find(ViewKey(view));
        if (v == views.end()) {
            return;
        }
        auto& s = images[v->second.uid];
        if (s.pending) {
            Resolve(s, clears ? Cleared : Resumed);
        } else if (!clears) {
            s.depth = v->second.depth;
            s.proxy = v->second.proxy;
            ++BucketFor(s).cold_loads;
        }
        s.depth = v->second.depth;
        s.proxy = v->second.proxy;
        s.sample_pixels = v->second.sample_pixels;
    };
    for (u32 i = 0; i < state.num_color_attachments; ++i) {
        const auto& cb = state.color_attachments[i];
        visit(cb.image_view, cb.is_clear != 0);
    }
    const auto& db = state.depth_stencil_attachment;
    if (db.has_depth || db.has_stencil) {
        // A combined depth/stencil view only fully overwrites the old contents if
        // every present aspect is cleared. One cleared aspect and one loaded
        // aspect must be reported as a resume, not a dead-store candidate.
        visit(db.image_view, (!db.has_depth || db.depth_clear) &&
                                 (!db.has_stencil || db.stencil_clear));
    }
}

void PassEnd(const RenderState& state) {
    std::scoped_lock lock{census_mutex};
    ++passes;
    const auto visit = [&](vk::ImageView view) {
        const auto v = views.find(ViewKey(view));
        if (v == views.end()) {
            return;
        }
        auto& s = images[v->second.uid];
        // Preserve a conservative outcome if an alias or repeated attachment
        // replaces an unresolved store before we observed its next use.
        Resolve(s, Other);
        s.depth = v->second.depth;
        s.proxy = v->second.proxy;
        s.sample_pixels = v->second.sample_pixels;
        s.pending = true;
        auto& b = BucketFor(s);
        ++b.stores;
        b.store_px += s.sample_pixels;
    };
    for (u32 i = 0; i < state.num_color_attachments; ++i) {
        visit(state.color_attachments[i].image_view);
    }
    const auto& db = state.depth_stencil_attachment;
    if (db.has_depth || db.has_stencil) {
        visit(db.image_view);
    }
    MaybeReport();
}

void Touch(u64 image_uid, vk::ImageLayout layout) {
    if (IsAttachmentLayout(layout)) {
        return;
    }
    std::scoped_lock lock{census_mutex};
    const auto it = images.find(image_uid);
    if (it == images.end() || !it->second.pending) {
        return;
    }
    Resolve(it->second, layout == vk::ImageLayout::eTransferDstOptimal ? Other : Read);
}

void Destroy(u64 image_uid) {
    std::scoped_lock lock{census_mutex};
    const auto it = images.find(image_uid);
    if (it == images.end()) {
        return;
    }
    Resolve(it->second, Destroyed);
    images.erase(it);
}

} // namespace Vulkan::AttachCensus
