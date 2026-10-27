// SPDX-License-Identifier: GPL-2.0-or-later
// gow3: GOW3_ATTACH_CENSUS=1 — which render-pass attachment stores does anything ever read?
//
// Every pass stores all its colour, depth and stencil attachments (Scheduler::BeginRendering).
// On a tiled GPU a store of contents nobody reads again is wasted bandwidth. This census does not
// change a store; it follows each stored attachment to the first thing that touches the image next
// and prints, every 10 s, how those stores ended:
//
//   read        a layout change to a sampled/storage/transfer-source use (Image::GetBarriers), or
//               an access to the full-size image that syncs a scene-scaling proxy
//   cleared     the next observed pass clears every present aspect before an observed read
//   resumed     the next pass loads it: the store was needed only because the pass was split
//   destroyed   the image was deleted without a read
//   other       a transfer write or an unclassified layout
//
// Counts are weighted by pixels x samples. The interval report lists new stores, resolved stores
// and still-pending images separately: resolutions may belong to an earlier interval. Reads that
// bypass Image::GetBarriers, guest readbacks, aliases, and subresource uses are not fully tracked.
// "Cleared" and "destroyed" are candidates, not proof that a store can be dropped.

#pragma once

#include "common/types.h"
#include "video_core/renderer_vulkan/vk_common.h"

namespace Vulkan {
struct RenderState;
}

namespace Vulkan::AttachCensus {

/// True when GOW3_ATTACH_CENSUS=1.
[[nodiscard]] bool Enabled();

/// The rasterizer picked `view` as an attachment of `image_uid`. `proxy`: the attachment is a
/// reduced-size or upscaler stand-in, not the guest image itself.
void Register(vk::ImageView view, u64 image_uid, bool depth, bool proxy, u64 sample_pixels);

/// A pass begins (called from Scheduler::BeginRendering) / ends (from EndRendering).
void PassBegin(const RenderState& state);
void PassEnd(const RenderState& state);

/// The image changes to `layout` for some use other than being an attachment.
void Touch(u64 image_uid, vk::ImageLayout layout);

/// The image is deleted.
void Destroy(u64 image_uid);

} // namespace Vulkan::AttachCensus
