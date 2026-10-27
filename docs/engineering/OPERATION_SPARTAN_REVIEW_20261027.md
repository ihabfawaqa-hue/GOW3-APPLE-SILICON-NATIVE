# Operation Spartan report review — 2026-10-27

## Scope and result

Reviewed the pasted report against local `HEAD` `f18b6dba2bb6eebfc468ff3dac83f85cbf63672c`, on
`sol/spartan-profile-attribution`. The report identifies public baseline `9ba0bf557b7f2eb98159f9227fdc86e83c976860`;
that is still the upstream-tracking revision, while the local branch is two commits ahead. The two
local commits add the engine-time diagnostic/early-buffer-release toggle and the video-decoder timing
diagnostic. They do not contain a heavy-scene GPU capture.

The report's GPU-bound explanation is a sound hypothesis, but the current repository does not yet
have a valid same-revision heavy-scene per-pass capture. No attachment-store, MSAA, copy scheduling,
shader-math, tessellation, or wave64 optimization is justified by the captures collected in this
review.

The provenance cited in the report matches the checked-in manifests: shadPS4 base
`b4e7ae776071ceb1dd35004577a8719481e1d258`, GoW3 GPU import `b907d8a9f2324ba5f514fbfe7de803e027c6ca26`,
and the locally built KosmicKrisp source `09a9fae26d5df276a23b3f66050cd0d1d227800a`. Local `HEAD`
is `f18b6dba2bb6eebfc468ff3dac83f85cbf63672c`, two commits ahead of the public baseline in the report.
The report's earlier lock-contention history is also documented in `STRUCTURAL_BOTTLENECK_20261024.md`;
it explains an earlier performance phase and does not establish today's bottleneck.

## Corrections to the benchmark interpretation

The README and `AB_ARGON_20261026.md` described 39.4, 41.0, and 37.9 FPS as heavy-scene means. Those
values come from the last 300 gameplay-candidate flips selected with `draws > 500`; they include
draw deltas from about 500 to over 5,000. They are mixed-workload late-run means, not means restricted
to the stated 2,270–2,486 draw band.

The tracked CSVs, filtered to the inclusive 2,270–2,486 draw band, contain only 40, 46, and 68 flips:

| Run | Matching flips | Mean frame | Mean FPS | Median | p95 |
|---|---:|---:|---:|---:|---:|
| `base_1` | 40 | 29.2 ms | 34.3 | 33.3 ms | 50.0 ms |
| `qos_1` | 46 | 26.4 ms | 37.8 | 33.3 ms | 33.3 ms |
| `prep2_1` | 68 | 26.0 ms | 38.5 | 33.3 ms | 33.4 ms |

The new `heavy_summary.py --draw-range MIN:MAX` option reproduces this filter. `--draws N` retains
its previous behavior. The exact-band results remain a weak one-run-per-configuration comparison;
draw count is only a scene proxy, the frame times are VBlank-quantized, and the machine was busy.
Neither the original mixed-workload values nor this small exact-band slice establish a QoS or worker
win. README performance wording has been corrected accordingly.

The corrected exact-band means imply **9.3–12.5 ms** must be recovered per frame to reach 60 FPS
(26.0–29.2 ms down to 16.67 ms). That is larger than the entire measured 0.88 ms specialization
plus flat-buffer cost, and much larger than the measured tessellation-disable upper bound from a
different, lighter scene. The report's 7.7–9.7 ms estimate was arithmetically correct for 38–41 FPS,
but those headline A/B means were not heavy-scene-only.

## Source checks, one claim at a time

| Report claim / proposal | Current source check | Review decision |
|---|---|---|
| No software 45 FPS cap; remaining steady-state work is likely GPU-heavy | No 45 FPS cap is established by the evidence. The A/B's 60 FPS high-draw windows lack a verified gameplay image; some are from startup. Current heavy-scene GPU work has not been measured on the same workload. | Keep GPU dominance as a hypothesis, not a measured diagnosis. The required 5.56–9.65 ms reduction arithmetic is correct for 45–38 FPS to 60 FPS. |
| Historical Metal trace proves the current heavy-frame bottleneck | The cited ~83 ms GPU frame is from the earlier ~7.2 FPS state, before major runtime and renderer changes; current pass attribution is unavailable. | Use it only to choose candidate pass classes, not as a current per-pass budget. |
| Per-draw specialization/CPU work can recover 4.5–6 ms | `GOW3_SPEC_STATS` data in `METAL_ENCODERS_20261026.md` measures `GetGraphicsPipeline` at 1.82 ms/frame, `RefreshGraphicsKey` at 1.70 ms, `GetProgram` at 1.26 ms, and specialization plus flat-buffer refresh at 0.88 ms. These timers are nested and cannot be added as independent savings. | Reject the report's 6–7 ms estimate for specialization. Even eliminating the measured 0.88 ms entirely cannot recover the corrected 9.3–12.5 ms gap in the strict heavy-slice means. |
| Tessellation is a multi-millisecond opportunity | The earlier `KK_SKIP_TESS` diagnostic changed 30.0 FPS to 32.5–33.4 FPS at ~726 draws, while omitting visible work. It bounds all tessellation and related splits together at about 2.5–3.4 FPS in that workload; the split-only savings are smaller. | Keep as a bounded, secondary opportunity; it is not a safe “skip tessellation” fix and has not been measured in the heavy scene. |
| Current heavy-frame per-pass GPU timing is missing | `GOW3_GPU_PROFILE=1` records Vulkan timestamp segments. `MarkPass` keys on dimensions, VS/PS hashes, and color/depth formats. The separate `MESA_KK_GPU_TIMES` patch reports GPU intervals per Metal command-buffer commit and its debug name; that is not, by itself, a per-render-pass breakdown. The diagnostic driver is under `/tmp/mesa-kosmickrisp-build312`, not the installed runtime driver. | Added sample count and layer count to the Vulkan profiler key and label in `vk_rasterizer.cpp`. A per-pass heavy capture and per-pass draw count remain open; no current heavy scene was captured. |
| The current GPU profile should be attributed to a heavy frame | Bounded launches stayed at the shell/intro route (3–5 draws/flip). The first Vulkan timestamp version used `eWait`; KosmicKrisp waits up to two seconds for an unavailable query, then marks the device lost. Logs showed query collection returning `ErrorDeviceLost` followed by the queue-submit assertion. The profiler now requests availability without waiting, skips incomplete slices without resetting them, and discards zero/backward/>1 s segments. Its 25-second smoke completed without device loss, but still skipped 818 slices and dropped 124 invalid segments; it is not reliable gameplay attribution. The Metal HUD stayed enabled. | Device-loss failure addressed for this diagnostic path; reject all shell captures as heavy-scene evidence. Use KosmicKrisp's asynchronous commit feedback for the heavy-scene profile, not these partial Vulkan-query numbers. |
| Resolution matrix can determine pixel sensitivity | `GOW3_RENDER_RES` is implemented in `vk_temporal_upscaler.cpp` as a render-size override; the existing renderer reports pass dimensions. The report correctly requires validating that the override changes scene raster work rather than only presentation. | Run only after a deterministic heavy-scene route exists; no resolution A/B was attempted on the invalid shell scene. |
| A diagnostic no-MSAA knob is readily available | `GOW3_NO_MSAA` is absent from the checked-in `third_party/gow3gpu` tree. The report's citation is to an upstream option, not a current local runtime control. | Do not plan an A/B until the option is explicitly ported and its rendering semantics understood. |
| Every dynamic-rendering attachment is stored; loads are clear-or-load | `vk_scheduler.cpp` uses `eStore` for all color, depth, and stencil attachments; load is `eClear` only when the corresponding clear flag is set, otherwise `eLoad`. | Verified. Do not globally weaken stores or loads: aliasing and later guest reads make liveness proof necessary. |
| Apple load/store and multisample resolve behavior creates a possible optimization | Apple's current Metal guide confirms that discard/load/store choices control render-pass memory work, and resolve-only multisample storage discards the unresolved sample data. | The report frames this as a measurement target, correctly. Vulkan/KosmicKrisp mapping and guest-visible use are unmeasured; only resources proven dead or resolve-only are candidates. [Apple load/store guide](https://developer.apple.com/documentation/metal/setting-load-and-store-actions), [resolve-only action](https://developer.apple.com/documentation/metal/mtlstoreaction/multisampleresolve). |
| Dirty texture uploads can end rendering | `TextureCache::RefreshImage()` calls `scheduler.EndRendering()` before buffer acquisition, detiling, and image upload. | Verified. Hoisting needs producer/read dependency proof; encoder counts alone do not establish a safe reorder. |
| Fragment shader translation and attachment policy may contain large savings | The fragment precision policy and conservative attachment operations are real source facts, but the current heavy pass timings and shader identities are missing. | Investigate only after current heavy-pass attribution; no global fast-math or store-op change. |
| Tessellation/compute may be batched or cached | `METAL_ENCODERS_20261026.md` gives a bounded result from a sampled ~727-draw workload; the pasted report acknowledges that its skip-all-tess A/B is not a production-quality result. | Keep secondary. No heavy-scene tessellation timing or dependency-complete reuse proof exists. |
| Metal tessellation preparation can be reused or started earlier | Apple's tessellation guide says compute-produced factors/control data need not be regenerated each frame if still valid, and recommends running compute early. | Technically sound as a candidate. No complete input-generation key or no-dependency-across-draw proof exists here, so neither reuse nor cross-draw batching is implemented. [Apple tessellation guide](https://developer.apple.com/library/archive/documentation/Miscellaneous/Conceptual/MetalProgrammingGuide/Tessellation/Tessellation.html). |
| `GOW3_NO_MSAA`, wave64, pipeline recipes, or asynchronous readback are immediate fixes | These are candidate investigations, with the report itself requiring usage/liveness evidence. Some require a current shader or resource census. | No changes made: no evidence supports their applicability to the active heavy workload. |
| Cutscene audio issue is resolved by the GPU findings | The cutscene audio route is separate. The previous decoder-instrumented run produced AJM activity but no `PS4_VIDEODEC_LOG` output or valid rendered movie; the new shell GPU captures are also unrelated. | Still unresolved; no audio-speed conclusion is drawn from these runs. |

## Disposition of the proposed engineering backlog

| Priority item | Checked against this tree / local tooling | Disposition |
|---|---|---|
| P0: current heavy-frame per-pass timing | `GOW3_GPU_PROFILE` is checked in; the KosmicKrisp commit-timing patch exists only in the local diagnostic Mesa build. Current automatic runs did not enter the target scene. | Partially enabled; no valid measurement yet. |
| P0: pass/shader/sample identity | Pass labels include dimensions, VS/PS hashes and formats. Sample count and layer count are now part of the profiler key and label; a draw count per pass is not yet present. | Partial and compiled; smoke confirms sample/layer fields print. The Vulkan query data is incomplete on this driver, so it is not accepted as a profiling result. |
| P0: hot-shader MSL dump | `MESA_KK_MSL_DIR` is in the local diagnostic Mesa source patch. | Await a valid top-shader identity; no shader dump or edit yet. |
| P0: 1080p/900p/720p matrix | `GOW3_RENDER_RES` exists, but no exact heavy scene was reached. | Not run; would be uninterpretable on the shell route. |
| P0: Metal counters | No current heavy-scene Xcode/Instruments counter capture exists. The bounded launcher route did not render gameplay. | Not run; first solve the reproducible scene route. |
| P0: MSAA A/B | The checked-in tree has no `GOW3_NO_MSAA` knob. | Not run; do not substitute a one-sample path as a production change. |
| P0: attachment store/load liveness census | Scheduler uses unconditional stores and clear-or-load; there is no guest resource liveness census in this path. | Not implemented; collect liveness data before changing load/store actions. |
| P1: dead-store elimination / MSAA target classification | No proof that stored samples are dead or that unresolved MSAA samples are not later consumed. | No code change. |
| P1: move or batch texture uploads/copies | `RefreshImage()` ends rendering; prior encoder census only covered a lighter sampled workload. | No reorder until same-frame producer dependencies and GPU cost are known. |
| P1: optimize hot fragment MSL / IR CSE / selective precision | Source has a GoW3-specific fragment math policy, but there is no current heavy-frame shader ranking. | No global math or precision change; await hot shader hashes and image comparisons. |
| P1: wave64 comparison | The tree contains `LowerWave64BallotPass` and SPIR-V ballot/read-lane lowering. No heavy hot-shader usage census exists. | Do not backport the named upstream change without evidence that affected patterns execute here. |
| P1: tessellation timing, exact-result cache, batch, scratch reuse | Prior `KK_SKIP_TESS` data is not a valid visual configuration and came from a ~727-draw workload. No complete dependency key or heavy tessellation profile is demonstrated. | Secondary; no change until separate costs/dependencies are measured. |
| P1: pixel/pass census, shadow split, post-pass fusion | Dimensions and shader hashes are available in pass profiling, but no current heavy pass table or resource graph exists. | Not run; defer until a valid capture. |
| P2: per-thread sampler cache / image generations | `GetSampler()` hashes state and uses a shared mutex; there is no current timing showing it is material. | No change; would target CPU/thermal cost, not a proven GPU gap. |
| P2: synchronous readback / eviction | `GarbageCollectImages()` can request synchronous image writeback; no current transition trace attributes a hitch to it. | No asynchronous ownership redesign without a measured transition stall and generation-safe writeback plan. |
| P2: SceneTargets cleanup | `SceneTargets::Forget(image_uid)` already runs from image deletion. | Existing fix; do not duplicate it. |
| P2: pipeline preparation/cache | Pipeline warm-up and worker-cache seeding exist. Current diagnostics report warm compile behavior; no new heavy-scene compile stall was captured. | No new async compute path; preserve execution correctness and gather a real first-use stall first. |
| P2: command BO pool | The 1024-entry change belongs to the external local KosmicKrisp checkout, not this imported GPU source. No current pool-miss census is recorded. | Do not enlarge again; measure the external driver's current high-water/miss data first. |
| P2: CPU and thermal soak | No current same-scene thermal pair was collected in this review. | No CPU micro-optimization attributed to FPS. |
| P2: cutscene clock/audio telemetry | Existing audio/decoder logging did not reach a validated movie in the available harness. | Still a separate open issue; no buffer or clock change. |
| P3: submit coalescing | Existing submit trace notes about three queue submits per flip, but that sample is not a current heavy-scene profile. | Do not revisit unless current instrumentation shows materially more submits. |
| P3: generic encoder reduction | The ~38 encoder count is from the earlier sampled workload, not the heavy scene. | Do not optimize counts alone; measure each boundary in the target scene. |
| P3: MoltenVK | Existing feature probes report required robust-buffer/null-descriptor features unavailable on the tested MoltenVK path. | Keep the current KosmicKrisp route for this renderer. |

## Completeness pass against the full proposed experiment list

This second pass checks the detailed experiments and guardrails in the report's engineering handoff,
including the items that were only grouped in the table above. “Open” means explicitly not completed;
it is not a recommendation to change production behavior without its stated evidence.

| Report item | Current evidence and disposition |
|---|---|
| Reproducible heavy-scene benchmark with revision, scene, draws, resolution, cache, thermals, mean/median/p95/p99 | **Open.** The archived CSV draw-range summary is reproducible, but it is not a deterministic scene launcher or a fresh current-HEAD run. It lacks controlled cache/thermal state and only has one run per configuration. |
| Current heavy-frame Metal timing, top ten passes, shader/permutation attribution | **Open.** Vulkan labels carry dimensions, formats, VS/PS hashes, samples and layers; per-pass draw count is not yet recorded. The local KosmicKrisp patch reports asynchronous Metal commit intervals per command buffer, not a guaranteed exclusive time for each render pass. The capture stayed at shell/intro, so there is no heavy-frame ranking or shader identity result. |
| Generated MSL and GPU occupancy/bandwidth/texture/raster counters | **Open.** `MESA_KK_MSL_DIR` and GPU-time tracing exist in the local diagnostics patch, but no top-heavy-shader identity was captured. No current counter capture separates ALU, texture, bandwidth, occupancy, SIMD or raster limits. |
| 1080p/900p/720p resolution matrix | **Open.** `GOW3_RENDER_RES` is a live scene-raster override and the renderer logs raster and half-resolution dimensions. No matching heavy scene was reached, so no matrix was run. |
| Diagnostic MSAA A/B and per-target unresolved-sample use | **Open.** `GOW3_NO_MSAA` is not in the checked-in tree. Do not force one sample or use resolve-only backing until each target's later guest-visible uses are classified. |
| Attachment store and load liveness census; dead-store elimination | **Open.** The scheduler stores color/depth/stencil and clears or loads them. No liveness tracker proves that a later sample, copy, alias, or guest read is absent, so no store/load action was weakened. |
| Hoist dirty uploads; batch `copy_image` and `CopyBufferToImage` | **Open.** `TextureCache::RefreshImage()` ends rendering before detile/upload; the earlier encoder census saw about 3.8 `copy_image` and 1.0 buffer-to-image copies per flip in a ~727-draw workload. No heavy-scene GPU cost or producer-dependency proof supports reordering yet. |
| Hot-fragment MSL review, IR CSE, selective precision | **Open.** The existing fragment `NoContraction` policy already changes generated math semantics because KosmicKrisp maps it to safe math. No current hot shader was captured; no extra global fast-math or precision relaxation was made. |
| Wave64 ballot/read-lane/MBCNT census and upstream `2f40f87b5bc834f1fcadefa009f704b4e570e481` comparison | **Open.** The vendored lowering exists, but no hot GoW3 compute/tessellation shader was shown to use the affected pattern. The upstream change remains a candidate only if that census finds it. |
| Tessellation preparation time, result cache, batching, scratch reuse | **Open for the heavy scene.** The lighter diagnostic counted about 5.4 patch draws and 25 libkk kernel dispatches per flip; skipping all tessellation changed 30.0 FPS to 32.5–33.4 FPS with an incorrect picture, bounding all tessellation work and splits at roughly 2.5–3.4 FPS in that test. The split-only saving is smaller; no complete dependency key or safe batching proof exists. |
| Pixel-cost census, shadow raster/resolve split, post-pass fusion | **Open.** Pass dimensions and shader hashes are available, but there is no heavy-frame pass list/resource graph to rank these candidates. |
| Shader first-use recipe preparation; persistent compute/tessellation cache; cache-save/p99 correlation | **Not implemented as proposed.** Ordinary graphics compilation can be asynchronous; compute and tessellation compilation is synchronous. The existing warm cache reports 1,077 graphics and 3 compute pipelines, and warm startup reduces pipeline-build time from about 28.6 s to 2.5 s. Recent windows reported zero compiles. The periodic background cache writer has not been correlated against p99 spikes. These are first-use/stutter investigations, not demonstrated steady-state fixes. |
| Transition readbacks, every forced `scheduler.Finish()`, versioned async eviction | **Open for a current transition trace.** Synchronous writeback during pressured image eviction protects guest memory from a stale deferred readback. An earlier load measured one 15.5 MiB readback at about 12.2 ms; that does not establish a recurring heavy-frame cost. Any async design needs generation-safe ownership and stale-result rejection. |
| SceneTargets lifetime stress | **Existing cleanup verified in source, stress test open.** `DeleteImage()` calls `SceneTargets::Forget()` and deferred destruction; repeated transition memory-plateau testing was not done in this review. |
| Per-thread sampler cache and write-generation tracking | **Open, measurement-gated.** `GetSampler()` hashes the complete sampler/depth/LOD-bias key and takes a shared-cache mutex. No timing shows it is material. A TLS fast path would need complete-key and cache-generation invalidation; generation tracking for image writes must preserve a hash fallback where writers are not observed. |
| Command BO pool miss/high-water census | **Open in the external driver.** The local patch already raises `KK_CMD_POOL_BO_MAX` from 32 to 1024. No current miss/high-water data justifies another pool change. |
| CPU critical-path and thermal-soak A/B | **Open.** The latest TSO/QoS/worker A/B does not establish a win. No current same-scene guest-main/DrawRec/VkRecorder critical-path or cold-versus-sustained thermal pair was collected; a fanless M2's thermal effect remains a factor to control, not an attributed fix. |
| Cutscene timestamp chain, realtime-safe audio ring counters, VideoToolbox | **Open and separate from gameplay GPU work.** The user's symptom covers story movies and in-engine scenes. No validated movie/scene run has timestamps across asset read, AJM, PCM, AudioOut, CoreAudio, VideoDec, flip and presentation. No callback logging/buffering or decoder-backend change is justified without that trace; ring counters must be preallocated/atomic with no callback I/O. VideoToolbox remains conditional on proof of decoder CPU contention. |
| Queue coalescing, generic encoder reduction, larger BO pool, MoltenVK | **No change.** Prior data shows about three Vulkan submits and about 38 Metal encoders per flip only in a lighter sample; counts alone do not identify frame cost. The BO pool is already enlarged, and the tested MoltenVK path lacks required renderer features. Reopen only if current measurements invalidate those facts. |

The only accepted code change from this report is diagnostic: make Vulkan query collection nonblocking and
include sample/layer identity in pass keys. The other production optimizations remain measurement-gated;
the report's own correctness requirements rule out global store-op changes, one-sample substitutions,
unsafe copy movement, incomplete tessellation keys, shader skipping, and speculative audio buffering.

## Change made

The opt-in Vulkan profiler now includes the pipeline sample count and render layer count in its
aggregation key and printed label. Previously, distinct sample configurations could be merged under
the same dimensions/shader/format label. It now requests query availability without blocking the
render thread, leaves incomplete query slices untouched until they complete, and drops invalid
timestamps. This avoids KosmicKrisp's two-second query-wait timeout that turned the prior `eWait`
path into a device-lost error. The normal renderer remains unchanged when `GOW3_GPU_PROFILE` is
unset.

## Validation and remaining evidence gap

- `heavy_summary.py --draw-range 2270:2486 base_1 qos_1 prep2_1` produced the table above.
- The existing threshold summary still produces its former pooled results.
- `py_compile` and `git diff --check` passed for the benchmark-tool change.
- The local `ps4_app` Ninja target has no work because the profiler lives in the separate CMake GPU
  library. `/tmp/gow3gpu-arm64-dense-range-build` rebuilt the GPU library successfully with the
  profiler-label change (`vk_rasterizer.cpp` compiled and `libgow3gpu.dylib` linked).
- `python3 -m unittest discover -s tests` passed all 14 tests.
- The earlier `eWait` runtime smoke failed with `ErrorDeviceLost` during query collection. After
  switching to nonblocking availability checks, the 25-second smoke reached its deadline without
  device loss and printed the new sample/layer fields; however, it skipped 818 incomplete slices and
  discarded 124 invalid segments. Treat that as a safe diagnostic smoke, not valid timing data.
- The separate KosmicKrisp feedback path ran for 25 seconds without device loss and wrote 27,144
  `MESA_KK_GPU_TIMES` rows across 37 labels. It included 1080p and 2× MSAA pass labels, but the
  automated run remained at the shell/intro workload and its framebuffer was unverified. This proves
  the local driver tracer is active; it does not supply the target heavy-scene timing table.
- Repeated bounded automated launches did not reach a valid gameplay scene. A clean,
  reproducible loaded save or equivalent deterministic heavy-scene path is needed before reporting
  per-pass GPU time, resolution sensitivity, MSAA sensitivity, or FPS impact.
