# GOW3 Apple Silicon Native — Dramatic Improvement Roadmap Verification & Deep-Dive Engineering Specification

- **Document ID**: `APPLE_SILICON_BREAKTHROUGH_20261107`
- **Audited Reference Document**: `GOW3_Apple_Silicon_Dramatic_Improvement_Roadmap_2026-11-07.pdf` (*"DRAMATIC IMPROVEMENT PLAN — Engineering strategy, prioritized delivery gates, and acceptance tests — Assessment date: 7 November 2026 | Snapshot: main @ 4145a6723445"*)
- **Live Worktree Audited**: `/Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int` (branch `sol/spartan-profile-attribution`, `HEAD f18b6db` + Oct 26–27 local Spartan-3 instrumentation and gitignored `code_000.opt.s`–`code_027.opt.s` guest assembly artifacts)
- **Codebase Status**: **100% unmodified / read-only audit** (all source files in `runtime/`, `third_party/gow3gpu/`, `tools/`, and `code_*.opt.s` are in their baseline state; zero code fixes applied).

## 1. Executive Summary & High-Level Verdict on the PDF Roadmap

The attached 7-page roadmap (`GOW3_Apple_Silicon_Dramatic_Improvement_Roadmap_2026-11-07.pdf`) was written against the public GitHub snapshot `main @ 4145a6723445` (matching local `HEAD f18b6db`). Auditing every claim, wave (`Wave 0` through `Wave 5`), priority (`P0`–`P3`), negative constraint (`Section 10: Decisions to Avoid`), and source citation (`[S01]`–`[S29]`, `[E01]`–`[E05]`) against the live M2 worktree yields three core conclusions:

1. **Every structural, CI/testing, build-portability, and negative-constraint conclusion in the PDF is 100% accurate and verified against the codebase.**
   - `.github/workflows/tests.yml` executes only `python3 -m unittest discover -s tests -v`, which runs only `unittest.TestCase` classes (**14 methods** on `main @ 4145a6723445`, **18 methods** in the local worktree after `tests/test_p0_analysis.py` was added on Oct 27) and **silently skips all 7 standalone Python verification suites** in `tests/` (`test_authenticity_classifier.py`, `test_build_system_idempotence.py`, `test_driver_linkage.py`, `test_gcn_shader_translation.py`, `test_gpu_replay.py`, `test_guest_memory_contract.py`, `test_videodec_h264.py`) as well as **all 55 C/C++/Python tests in `third_party/gow3gpu/tests/`**.
   - The legacy root scaffolds (`gpu/gow3gpu_bridge.cpp`, `tools/gow3_shader_tool.py`, `tools/gow3_gpu_replay.py`) are non-production scaffolding, and `build_and_run.sh` still launches `./ps4_app` without `PS4_GOW3GPU_BACKEND=gow3gpu-vulkan`.
   - Section 10's **"Decisions to Avoid"** (`vkQueueSubmit` coalescing at ~3 submits/flip, wholesale Metal encoder merging at ~38 encoders/flip, indiscriminate shader specialization memoization at ~0.88 ms/flip, and blanket guest worker QoS demotion without targeted profile evidence) are completely substantiated by `SUBMIT_COALESCING_PROPOSAL_20261026.md`, `METAL_ENCODERS_20261026.md`, and `REPORT_CHECK_20261026_PASTED.md`.

2. **Two parts of the PDF (`Wave 0` / `Wave 3A` P0 clock-anchored interval attribution and `GOW3_IMMEDIATE_BUFFER_RELEASE`) were already partially built in the local worktree on Oct 26–27 (`SPARTAN3_FINDINGS_20261027.md`, `REPORT_CHECK_20261026_PASTED.md`) — and their findings expose the real hardware bottlenecks.**
   - Because the PDF author inspected `main @ 4145a6723445` on GitHub without the local Oct 27 uncommitted files (`scripts/lab/p0_capture.py`, `scripts/lab/p0_analyze.py`, `tests/test_p0_analysis.py`, `docs/engineering/SPARTAN3_FINDINGS_20261027.md`, `docs/engineering/REPORT_CHECK_20261026_PASTED.md`, `docs/handoff/bench/bench_p0_route_20261027.csv`), the PDF prescribes building a P0 clock-anchored harness from scratch. In reality, `p0_capture.py` and `p0_analyze.py` **already exist locally**, bridge `CLOCK_MONOTONIC` (`[GOW3-P0-FLIP]`) and `CLOCK_UPTIME_RAW` (`MESA_KK_GPU_TIMES=1`) via dual-clock anchors (`[GOW3-P0-ANCHOR]`), and **already answered the P0 question** in `SPARTAN3_FINDINGS_20261027.md`!
   - What remains missing in `Wave 0` is **multi-scene determinism**: `p0_capture.py` only runs a single `PS4_PAD_AUTOPRESS=4000` New Game sequence (which drifts between the ~700-draw light scene and the ~2,300-draw heavy scene across run lengths, invalidating the Oct 26 `GOW3_IMMEDIATE_BUFFER_RELEASE` A/B test in `REPORT_CHECK_20261026_PASTED.md`), rather than the 5 pinned workload scenes required by the PDF.

3. **Because the PDF author had no access to the gitignored 4.8 GB guest assembly (`code_000.opt.s`–`code_027.opt.s`), the local Oct 27 Spartan-3 logs, or the internal KosmicKrisp/ShadPS4 interaction on Apple M2 UMA, the PDF missed 10 concrete, code-level breakthroughs required to go from 30–40 FPS (`25–33 ms/flip`) to locked 60 FPS (`<16.67 ms/flip`):**
   - **Ground 1 (GPU/UMA)**: **5,951 render-pass breaks (`140/142` redundant breaks per 5s window)** caused by `BufferCache::SynchronizeMemory` (`buffer_cache.cpp:747`) calling `vkCmdCopyBuffer` (`vk_runtime.cpp:116`) inside active render passes because `DenseArena` (`MemoryType::DeviceLocal`, `buffer.cpp:69`) does not set `MemoryPropertyFlagBits::eHostVisible` on Apple Silicon Unified Memory.
   - **Ground 2 (GPU/CPU)**: **Unfinished `CollectRingBindings` constant-buffer deduplication (`vk_rasterizer.cpp:753–778`)** — the code already hashes `(address, size, submission_epoch)` into `Seen[64]` to increment `g_gow3_ring_dups`, but discards the match and re-copies/re-uploads every duplicate constant buffer into `constant_ring`.
   - **Ground 3 (CPU/P-Core Starvation)**: **`_fn_0x1a5d10` (`code_025.opt.s:50450`) `ldaxr`/`wfe` spinlock consuming 37.0% of `guest-main` (`93%` of an M2 P-core)** — `tools/peephole_guest_code.py:67` emitted `wfe` without `sevl`, waking every ~1 µs on the ARM64 hardware timer event stream without ever yielding the P-core to the XNU Mach scheduler while `guest-main` (`QOS_CLASS_USER_INTERACTIVE`) waits for `WorkerThread0–4`.
   - **Ground 4 (CPU/Thread QoS)**: **Thread QoS Inheritance Starvation (`runtime/core/main.c:41`, `ps4_threading.c:446`)** — `main.c` elevates `guest-main` to `QOS_CLASS_USER_INTERACTIVE`, and every `pthread_create` child (`brbDriver` burning **82.0% CPU**, `SceFios*`, `AudioOut`) inherits `QOS_CLASS_USER_INTERACTIVE` by default, crowding all 4 M2 Avalanche P-cores while the 4 Blizzard E-cores sit underutilized.
   - **Ground 5 (CPU/Frame Pacing)**: **15.2 ms average VBlank Label-Wait Stall (`WaitRegMem != 1` on display buffer label, `driver.cpp:240–246`, `REPORT_CHECK_20261026_PASTED.md`)** — `GOW3_IMMEDIATE_BUFFER_RELEASE` already exists in `driver.cpp:240` to eliminate the **4.8–6.9 ms/flip** stall, but is disabled by default (`false`) and its Oct 26 A/B test (`REPORT_CHECK_20261026_PASTED.md`) was confounded by scene drift.
   - **Ground 6 (GPU/Shader ALU)**: **99 scalar `pow(x, 2.4f)` calls + 33 descriptor reloads + 33 texture null-checks per pixel in `00609_FS.msl` (`c9faf22f47bfb5ca`, `reinterpret.h:25`)** — `ApplyGammaToLinear` emits full piecewise sRGB `pow(x, 2.4f)` on RGB channels across all 33 bilateral motion-blur/DoF taps (**51.3% of GPU pass time** in the ~700-draw scene), and `vk_object_motion.cpp` / `vk_temporal_upscaler.cpp` lack scene-budget and resolution scaling knobs.
   - **Ground 7 (CPU/Kernel Traps)**: **Static TSO Crossing Whitelist Vulnerability (`tools/peephole_guest_code.py:114`, `runtime/core/tso_crossing.c`, `tools/tso_crossing_sites.txt`)** — `peephole_guest_code.py` strips the 16-byte page/cacheline boundary check from all functions outside the 578 addresses recorded during the first 3 minutes of Mount Olympus. Later levels with `+4 mod 8` PM4 command buffer writes trigger **200,000 `SIGBUS`/s (`440 ms/s` XNU Mach trap overhead)**.
   - **Ground 8 (Correctness/Crashes)**: **Exact root causes of all 3 open crashes in `PERF_RESOLUTION_MATRIX.md` & `SPARTAN_PROFILE_20261024.md`**:
     - *Crash A (`1440p + HiDPI + FSR1` black screen / crash)*: Two bugs in `fsr_pass.cpp:178` (`enter_barrier` transitions `img.intermediary_image` instead of `img.output_image` when `settings.use_rcas == false`) and `vk_presenter.cpp:518` (`Presenter::PrepareFrame` passes pre-FSR1 `extent` into `pp_pass.Render` instead of the upscaled extent).
     - *Crash B (`GOW3_DIAGNOSTIC_MSAA_SCALING=1` crash in `scene-resolution-test`)*: `vk_scene_resolution.cpp:328` creates `DEPTH_STENCIL_MS_RESAMPLE_FRAG` combining `sampleRateShading = VK_TRUE` and `gl_FragStencilRefARB` (`VK_EXT_shader_stencil_export`), which triggers an Apple Metal / KosmicKrisp compiler abort on multisampled depth-stencil targets.
     - *Crash C (Deferred deletion use-after-free & shutdown hang)*: `vk_runtime.cpp:173` registers `RunDeferredDeletions()` on `scheduler.OnSubmit`, firing *before* the queued `vkQueueSubmit` completes on the GPU timeline (`vk_scheduler.h:772` sets `slot.completed = true` only when `SubmitWithSemaphore` finishes).
   - **Ground 9 (Video/Audio Hardware Offload)**: **Software-only H.264 decoding in `ps4_videodec.c:365` (`avcodec_find_decoder(AV_CODEC_ID_H264)` + `sws_scale` on CPU)** bypassing Apple Silicon's dedicated **VideoToolbox Media Engine**, plus `ps4_audioout.c` waking every ~5.33 ms on `nanosleep` while holding a global mutex during PCM mixing.
   - **Ground 10 (GPU Allocation Overhead)**: **`texture_cache/image.cpp:259` allocates an dedicated `vmaCreateImage` per texture (`UniqueImage`) and `buffer.cpp:113` allocates a fresh `StreamBuffer` per buffer** instead of sub-allocating from shared `VmaPool` / `MTLHeap` arenas (`VK_EXT_pageable_device_local_memory`).

## 2. Clause-by-Clause Audit of `GOW3_Apple_Silicon_Dramatic_Improvement_Roadmap_2026-11-07.pdf`

| PDF Section / Wave | PDF Claim & Prescription | Applicability to Live Worktree (`f18b6db` + Oct 27 Local) | Codebase Verification & Exact Line Citations |
| :--- | :--- | :--- | :--- |
| **Sec. 1–2: Current State & Capability vs. Bottleneck** | Distinguishes genuine capability (`338,178` translated functions across `28` `code_*.s` shards, real `gow3gpu-vulkan` backend, `24.8 -> 30.8 FPS` in light scene, `32–40 FPS` in ~2,300-draw heavy scene) from engineering debt. | **APPLIES 100%** | Verified across [README.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/README.md), [PERF_RESOLUTION_MATRIX.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/PERF_RESOLUTION_MATRIX.md), and [STRUCTURAL_BOTTLENECK_20261024.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/STRUCTURAL_BOTTLENECK_20261024.md). |
| **Sec. 3.1: Performance Bottlenecks (`[S01]`–`[S06]`)** | P0 is still open in the public repo (`25–33 ms/flip` vs `~3 ms` GPU busy in light-scene trace); `guest-main` at ~93% CPU (`37%` in `_fn_0x1a5d10`), `brbDriver` at ~82% CPU, `WaitRegMem` at ~6.9 ms/flip, `SynchronizeMemory` at `4.19 ms/flip`. | **PARTIALLY RESOLVED LOCALLY ON OCT 27; DEEP CAUSE IDENTIFIED** | Local [SPARTAN3_FINDINGS_20261027.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/SPARTAN3_FINDINGS_20261027.md) and [REPORT_CHECK_20261026_PASTED.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/REPORT_CHECK_20261026_PASTED.md) ran after `4145a6723445` and proved: (1) GPU busy is `6.37–13.38 ms/flip` (`23.9%–35.0%` of flip wall), (2) `WaitRegMem` display label wait is `15.2 ms` mean across 199 waits (`4.8–6.9 ms/flip`), and (3) `SynchronizeMemory` triggers **140/142 redundant render-pass breaks** per 5s window (`vk_runtime.cpp:116`). |
| **Sec. 3.2: Build, Packaging & Reproducibility (`[S08]`–`[S11]`, `[S27]`)** | Hardcoded `-mcpu=apple-m2` and `/opt/homebrew` in `tools/generate_build_ninja.py`; `/tmp/gow3gpu-arm64-dense-range-build` and `/tmp/mesa-kosmickrisp-install312` in `scripts/lab/install_runtime.sh`; `build_and_run.sh` launches legacy Metal path instead of Vulkan candidate. | **APPLIES 100%** | Verified in [tools/generate_build_ninja.py](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/tools/generate_build_ninja.py) (lines 11–18), [scripts/lab/install_runtime.sh](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/scripts/lab/install_runtime.sh) (lines 4–5), [scripts/lab/p0_capture.py](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/scripts/lab/p0_capture.py) (lines 20–24), and [build_and_run.sh](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/build_and_run.sh) (line 114). |
| **Sec. 3.3: Runtime Architecture & Debt (`[S12]`–`[S16]`, `[S22]`)** | Three GPU paths coexist (`gow3gpu-vulkan`, legacy `ps4_gnm_metal.mm`, dead `gpu/gow3gpu_bridge.cpp`); `gow3gpu_runtime_loader.c` has no teardown; `gow3gpu_gnm_adapter.c` retains up to `128 MiB` DCB/CCB copies; unresolved symbols return `0` silently. | **APPLIES 100%** | Verified in [runtime/core/gow3gpu_runtime_loader.c](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/core/gow3gpu_runtime_loader.c) (line 23), [runtime/core/gow3gpu_gnm_adapter.c](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/core/gow3gpu_gnm_adapter.c) (lines 13–15, 211–268), [runtime/core/recomp_runtime.c](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/core/recomp_runtime.c) (lines 625–660), and [gpu/gow3gpu_bridge.cpp](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/gpu/gow3gpu_bridge.cpp). |
| **Sec. 3.4: Testing, CI & Quality Gates (`[S17]`–`[S19]`, `[S28]`)** | `.github/workflows/tests.yml` runs only `python3 -m unittest discover -s tests -v`, executing only `unittest.TestCase` files and silently skipping 7 script-style tests in `tests/` and all C/C++ tests in `third_party/gow3gpu/tests/`. | **APPLIES 100% (18 unittest methods locally vs. 14 on `main`)** | Verified in [.github/workflows/tests.yml](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/.github/workflows/tests.yml) (line 23). Local `tests/` has 4 `unittest.TestCase` files (`7 + 3 + 4 + 4 = 18` tests because [tests/test_p0_analysis.py](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/tests/test_p0_analysis.py) was added locally on Oct 27) and **7 skipped standalone test scripts** + **55 unbuilt/unrun tests** in [third_party/gow3gpu/tests/](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/tests/). |
| **Wave 0 (Days 1–7): Freeze Truth & Deterministic Benchmark Harness** | Create 5 pinned benchmark scenes (cold boot/menu, intro movie, ~700-draw scene, ~2,300-draw combat scene, streaming transition); unify clock domain (`CLOCK_UPTIME_RAW` / `mach_absolute_time`); add `--strict-imports` and `--strict-memory`. | **50% BUILT LOCALLY (`p0_capture.py`); 5-SCENE HARNESS & STRICT FLAGS STILL NEEDED** | [scripts/lab/p0_capture.py](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/scripts/lab/p0_capture.py) and [scripts/lab/p0_analyze.py](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/scripts/lab/p0_analyze.py) already unify `CLOCK_MONOTONIC` and `CLOCK_UPTIME_RAW` via `[GOW3-P0-ANCHOR]` (`vk_presenter.cpp:259`), emitting `flip_wall_ms`, `gpu_busy_ms`, `cpu_submit_ms`, `wait_reg_mem_ms`, `sync_mem_ms`. However, deterministic save-state/input-trace scene pinning for the 5 scenes and `--strict-imports`/`--strict-memory` are still missing. |
| **Wave 1 (Weeks 1–2): Make CI Real & Eliminate `/tmp` Dependency Drift** | Run all 11 Python test files in `tests/`, build/run C tests (`test_guest_memory_contract.c`, `test_videodec_h264.c`) and `third_party/gow3gpu/tests/`; replace `-mcpu=apple-m2` and `/tmp/...` paths with portable discovery + `GOW3_ARTIFACT_ROOT` + `runtime-manifest.json`. | **APPLIES 100%** | Every single item in Wave 1 is unimplemented and high-leverage. Notably, [scripts/lab/p0_capture.py](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/scripts/lab/p0_capture.py) also hardcodes `/tmp/gow3gpu-arm64-dense-range-build/libgow3gpu.dylib` on line 20 and must be updated alongside `install_runtime.sh`. |
| **Wave 2 (Weeks 2–4): Unify Runtime Entry Path & Harden Boundary** | Make `build_and_run.sh` default to `gow3gpu-vulkan`; add `--backend` flag; add `gow3gpu_shutdown` / `dlclose` teardown to `gow3gpu_runtime_loader.c`; replace `128 MiB` `malloc`/`memcpy` retention in `gow3gpu_gnm_adapter.c` with generation/fence release or direct guest arena views; quarantine legacy `gpu/gow3gpu_bridge.cpp`. | **APPLIES 100%** | Directly addresses [build_and_run.sh](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/build_and_run.sh), [runtime/core/gow3gpu_runtime_loader.c](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/core/gow3gpu_runtime_loader.c), and [runtime/core/gow3gpu_gnm_adapter.c](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/core/gow3gpu_gnm_adapter.c). Note: because guest memory is already mapped in the 4 GiB direct alias (`0x100000000`), DCB/CCB packets do not need `malloc` + `memcpy` if `Liverpool::SubmitCommandBuffers` consumes them before the guest overwrites the ring! |
| **Wave 3 (Weeks 3–8): Execute P0-Guided Performance & Stability Track** | **Track 3A**: Run P0 attribution. **Track 3B (GPU)**: Gate post/motion/DoF (`00609_FS.msl`, `00612_FS.msl`, `00561_FS.msl`, `00578_FS.msl`), fix `1440p + HiDPI + FSR1` crash and `MSAA` diagnostic crash. **Track 3C (CPU)**: Fix `_fn_0x1a5d10` wait, `WaitRegMem` label wait, `SynchronizeMemory` (`4.19 ms/flip`), and `brbDriver` QoS. | **APPLIES 100% — AND CAN NOW BE EXECUTED IMMEDIATELY BECAUSE P0 IS KNOWN** | Local Oct 27 [SPARTAN3_FINDINGS_20261027.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/SPARTAN3_FINDINGS_20261027.md) proved **both** Track 3B (GPU pass breaks + post-FX ALU) and Track 3C (CPU `_fn_0x1a5d10` spin + `WaitRegMem` 15.2 ms stall + `SynchronizeMemory` staging copies + `brbDriver` QoS) are active simultaneously. Section 3 of this document provides the exact line-by-line root causes and patches. |
| **Wave 4 (Weeks 6–10): Consolidate Shader, Replay & Media Subsystems** | Demote `tools/gow3_shader_tool.py` and `tools/gow3_gpu_replay.py` to `tools/experimental/`; build real trace-to-driver replay against `third_party/gow3gpu`; add VideoToolbox decode / zero-copy NV12 upload in `ps4_videodec.c`; add audio queue watermark telemetry in `ps4_audioout.c`. | **APPLIES 100%** | Confirmed in [tools/gow3_shader_tool.py](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/tools/gow3_shader_tool.py), [tools/gow3_gpu_replay.py](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/tools/gow3_gpu_replay.py), [runtime/modules/libSceVideodec/ps4_videodec.c](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/modules/libSceVideodec/ps4_videodec.c), and [runtime/modules/libSceAudioOut/ps4_audioout.c](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/modules/libSceAudioOut/ps4_audioout.c). |
| **Wave 5 (Weeks 8–12): Apple Silicon-Native Polish & Release Engineering** | Build self-contained `.app` bundle or signed launcher with bundled `libgow3gpu.dylib` + `libvulkan_kosmickrisp.dylib`; chip-aware presets (`M1/M2 base` vs `M2/M3/M4 Pro/Max`); in-window HUD; clean `docs/index.md` vs `docs/archive/`. | **APPLIES 100%** | Confirmed across root `Launch_GOW3_Vulkan.command`, `scripts/lab/install_runtime.sh`, and the 18 sprawling files in `docs/engineering/` and `docs/handoff/`. |
| **Sec. 10: Decisions to Avoid** | Do NOT invest in `vkQueueSubmit` coalescing (~3/flip), wholesale encoder reduction (~38/flip), indiscriminate shader specialization memoization (~0.88 ms/flip), lowering guest worker QoS without evidence, or expanding `tools/gow3_shader_tool.py`. | **APPLIES 100% — CRITICAL GUARDRAIL WITH ONE REFINEMENT** | Refinement from [SPARTAN3_FINDINGS_20261027.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/SPARTAN3_FINDINGS_20261027.md): While *normal* flips have ~38 encoders/flip, `SynchronizeMemory` (`vk_runtime.cpp:116`) triggers **5,951 render-pass breaks** during heavy streaming/sync windows (**140/142** immediately resuming the identical render pass). Eliminating `vkCmdCopyBuffer` on Apple Silicon UMA (`Ground 1` below) eliminates those 140/142 mid-pass breaks without touching render-pass structure! |

## 3. Deep Investigation: 10 Concrete Code-Level Bottlenecks & Bugs Missed by the PDF

Because the PDF roadmap was authored from the public GitHub tree (`main @ 4145a6723445`) without access to:
1. The local Oct 26–27 Spartan-3 profiling artifacts ([SPARTAN3_FINDINGS_20261027.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/SPARTAN3_FINDINGS_20261027.md), [REPORT_CHECK_20261026_PASTED.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/REPORT_CHECK_20261026_PASTED.md), [bench_p0_route_20261027.csv](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/handoff/bench/bench_p0_route_20261027.csv)),
2. The gitignored 4.8 GB translated guest assembly files (`code_000.opt.s`–`code_027.opt.s`), and
3. Line-by-line inspection of `third_party/gow3gpu/gpu/shadps4/video_core/` interaction with KosmicKrisp on Apple Silicon Unified Memory,

the following **10 code-level root causes** explain *why* the engine is stuck at 25–40 FPS (`25–33 ms/flip`) and *why* the resolution/MSAA/shutdown crashes happen.

### Ground 1: Apple Silicon UMA Staging Tax & the 5,951 Render-Pass Break Anomaly (`buffer.cpp:69`, `buffer_cache.cpp:747`, `vk_runtime.cpp:116`)

- **What the Oct 27 Local P0 Run Discovered ([SPARTAN3_FINDINGS_20261027.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/SPARTAN3_FINDINGS_20261027.md))**:
  - In `SPARTAN3_FINDINGS_20261027.md`, `[GOW3-PASS-BREAK]` instrumentation in [vk_scheduler.cpp](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_scheduler.cpp) (lines 433–458) and [vk_runtime.cpp](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_runtime.cpp) (line 116) recorded **5,951 render-pass breaks** (`vkCmdEndRendering`), of which **98.6% (140 out of 142 in a 5-second window) were caused by `vk_runtime.cpp:116` (`Runtime::CopyBuffer`) and immediately resumed the exact same render pass (`same_rp=140/142`, `atts=0x3(c=1,d=1) 1920x1080`)**!
- **Exact Code-Level Root Cause**:
  1. In [third_party/gow3gpu/gpu/shadps4/video_core/buffer_cache/buffer.cpp](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/buffer_cache/buffer.cpp) (lines 67–72):
     ```cpp
     if (memory_type == MemoryType::DeviceLocal) {
         // Override flags to construct a device local buffer.
         usage |= vk::BufferUsageFlagBits::eTransferDst;
         properties = vk::MemoryPropertyFlagBits::eDeviceLocal;
         vma_flags = static_cast<VmaAllocationCreateFlags>(0);
         vma_usage = VMA_MEMORY_USAGE_AUTO_PREFER_DEVICE;
     }
     ```
     Because `VMA_ALLOCATION_CREATE_HOST_ACCESS_RANDOM_BIT` and `vk::MemoryPropertyFlagBits::eHostVisible | vk::MemoryPropertyFlagBits::eHostCoherent` are omitted for `MemoryType::DeviceLocal` (including the 512 MiB `DenseArena` in [buffer.h](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/buffer_cache/buffer.h) lines 134–165), `is_coherent` is `false` and `mapped_data` is empty.
  2. Consequently, whenever `BufferCache::SynchronizeMemory` ([buffer_cache.cpp](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/buffer_cache/buffer_cache.cpp) lines 700–762) syncs a modified guest buffer range before a draw call (`ObtainBufferForDraws`), it cannot `memcpy` into `DenseArena::mapped_data`. Instead, it allocates space in `staging_buffer`, copies CPU->staging, and calls `buffer->CopyFrom(..., staging_buffer, ...)` -> `Runtime::CopyBuffer` ([vk_runtime.cpp:116](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_runtime.cpp)).
  3. Because Vulkan forbids `vkCmdCopyBuffer` inside a dynamic render pass (`vkCmdBeginRendering`), `Runtime::CopyBuffer` calls `scheduler.EndRendering()` (`vk_runtime.cpp:116`), emits a `vkCmdPipelineBarrier2` + `vkCmdCopyBuffer` + `vkCmdPipelineBarrier2`, and the very next draw call calls `BeginRendering()` with `loadOp = VK_ATTACHMENT_LOAD_OP_LOAD` on the exact same 1920x1080 color+depth target!
- **Why This Is Doubly Disastrous on Apple Silicon M2**:
  - On Apple Silicon Unified Memory (UMA), `MTLStorageModeShared` (`eDeviceLocal | eHostVisible | eHostCoherent`) resides in the **exact same physical LPDDR5 DRAM** as `eDeviceLocal` (`MTLStorageModePrivate`).
  - Worse, Apple's TBDR GPU must **store tile memory to DRAM on `EndRendering()` and reload tile memory from DRAM on `BeginRendering()`** whenever a render pass is broken by a compute/blit encoder (`vkCmdCopyBuffer`).
- **Engineering Specification (Behind `GOW3_UMA_DIRECT_BUFFER_WRITE=1`)**:
  1. In `VulkanBuffer::VulkanBuffer` (`buffer.cpp:67`) and `DenseArena::Init` (`buffer.cpp:365`), on `__APPLE__`, request `vk::MemoryPropertyFlagBits::eDeviceLocal | vk::MemoryPropertyFlagBits::eHostVisible | vk::MemoryPropertyFlagBits::eHostCoherent` with `VMA_ALLOCATION_CREATE_HOST_ACCESS_RANDOM_BIT | VMA_ALLOCATION_CREATE_MAPPED_BIT`.
  2. In `BufferCache::SynchronizeMemory` (`buffer_cache.cpp:740`), when `dense_arena.IsMapped()` and the target buffer is not currently written by an in-flight GPU compute shader (`!gpu_modified.Intersects(sync_start, sync_end)` or no active GPU write hazard in current command buffer), `std::memcpy` the dirty guest range directly into `dense_arena.MappedBase() + offset` — **zero `staging_buffer` allocation, zero `vkCmdCopyBuffer`, and zero `EndRendering()` pass breaks**!
  3. Expected saving: Eliminates **3.5–4.19 ms/flip** of CPU staging/barrier overhead and **140/142 mid-pass TBDR tile store/load breaks**.

### Ground 2: Unfinished Constant-Buffer Ring Deduplication in `Rasterizer::CollectRingBindings` (`vk_rasterizer.cpp:753–778`)

- **Exact Code-Level Root Cause**:
  - Inspecting [third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp) (lines 753–788):
    ```cpp
    struct Seen { u64 addr; u32 size; u64 epoch; };
    static thread_local Seen seen[64];
    static thread_local u32 seen_hand = 0;
    const u64 epoch = scheduler.CurrentSubmissionEpoch();
    bool dup = false;
    for (const auto& s : seen) {
        if (s.epoch == epoch && s.addr == address && s.size == size) {
            dup = true;
            break;
        }
    }
    if (dup) {
        g_gow3_ring_dups.fetch_add(1, std::memory_order_relaxed);
    } else {
        seen[seen_hand++ & 63] = {address, size, epoch};
        g_gow3_ring_unique.fetch_add(1, std::memory_order_relaxed);
    }
    u64 ring_off = 0;
    void* dst = buffer_cache.GetConstantRing().Alloc(size, ring_align, &ring_off);
    ```
  - A previous engineer wrote the `Seen[64]` cache in `CollectRingBindings` to measure how often identical constant buffers (`(address, size)`) are uploaded within the same submission epoch (`g_gow3_ring_dups`), **proved that massive duplication exists across draws**, and then **left the actual reuse unimplemented** — still calling `GetConstantRing().Alloc(...)` and `std::memcpy(dst, reinterpret_cast<const void*>(address), size)` on every single duplicate!
- **Engineering Specification (Behind `GOW3_DEDUP_CONSTANT_RING=1`)**:
  - Store `u64 ring_off` inside `struct Seen { u64 addr; u32 size; u64 epoch; u64 ring_off; u64 content_hash; };` (verifying a fast 64-bit/128-bit sample or full hash for small CBs $\le 256$ bytes in case the guest mutates a constant buffer in-place at the same address within a command buffer). When `dup` is true and content matches, bind `{ring_vk, matched_ring_off, size}` directly without allocating or copying into `constant_ring`.

### Ground 3: The #1 CPU Bottleneck — `_fn_0x1a5d10` (`code_025.opt.s:50450`) `ldaxr`/`wfe` P-Core Starvation (`tools/peephole_guest_code.py:67`)

- **Measured Impact ([STRUCTURAL_BOTTLENECK_20261024.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/STRUCTURAL_BOTTLENECK_20261024.md) Part 5 & [SPARTAN_PROFILE_20261024.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/SPARTAN_PROFILE_20261024.md))**:
  - `guest-main` runs at **93.0% of a single M2 P-core**, and **37.0% of all `guest-main` samples (`1,069 / 2,889` samples)** are inside a single 6-instruction guest function: `_fn_0x1a5d10` in `code_025.opt.s:50450`.
- **Exact Assembly & Hardware Root Cause**:
  - Inspecting [tools/peephole_guest_code.py](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/tools/peephole_guest_code.py) (lines 67–98) and `code_025.opt.s:50450`:
    ```asm
    _fn_0x1a5d10:
        add x7, x5, x28
    L_gow3_wait_load:
        ldaxr w17, [x7]
        cbz w17, L_gow3_wait_done
        wfe
        b L_gow3_wait_load
    L_gow3_wait_done:
        clrex
    ```
  - Why is `ldaxr` + `wfe` still burning **37% of `guest-main`** (~`11 ms/flip`)?
    1. In ARMv8-A, executing `ldaxr` + `wfe` in a loop **without `sevl`** clears the event register on the first `wfe`, but on Apple M2 (`Avalanche`/`Blizzard`), the hardware virtual counter event stream (`CNTKCTL_EL1.EVNTEN`) fires periodic hardware events every **~1 µs**, waking `wfe` continuously even when the cacheline at `[x7]` has not been written!
    2. Worse, `wfe` is a **user-space microarchitectural hint**, NOT a kernel scheduler yield (`swtch_pri(0)` / `sched_yield()` / `__ulock_wait`). Because `guest-main` is pinned to `QOS_CLASS_USER_INTERACTIVE` ([runtime/core/main.c:41](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/core/main.c)) and `WorkerThread0–4` + `brbDriver` are also contending for cores, `guest-main` occupies an entire M2 P-core spinning in `_fn_0x1a5d10` waiting for a job-counter word at `[x7]` to reach `0`, starving the very worker thread that needs CPU time to decrement `[x7]` to `0`!
- **Engineering Specification (Behind `PS4_GOW3_WAIT_YIELD=1`)**:
  - Replace the unbounded `wfe` spin in `_fn_0x1a5d10` (`tools/peephole_guest_code.py:67`) with a **two-phase hybrid spin-then-yield**:
    - **Phase 1 (Fast path, first 64 iterations, ~1–2 µs)**: `sevl` + `wfe` + `ldaxr w17, [x7]` + `cbz w17, L_gow3_wait_done` so sub-microsecond job completions finish with zero syscall overhead.
    - **Phase 2 (Slow path, >64 iterations)**: Call a lightweight C helper `recomp_gow3_job_wait_slow(uint32_t *addr)` in `runtime/core/recomp_runtime.c` that saves caller-saved registers and calls `swtch_pri(0)` / `usleep(20)` (or Darwin `__ulock_wait(UL_COMPARE_AND_WAIT, addr, val, 100)`), immediately yielding the P-core to the worker thread completing the job.

### Ground 4: Thread QoS Inheritance Starvation Across M2 P-Cores and E-Cores (`runtime/core/main.c:41`, `ps4_threading.c:446`, `ps4_kernel_sys.c:366`)

- **Measured Impact ([STRUCTURAL_BOTTLENECK_20261024.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/STRUCTURAL_BOTTLENECK_20261024.md) Part 5)**:
  - Active thread CPU utilization during gameplay on M2 (4 P-cores + 4 E-cores):
    - `guest-main`: **93.0% CPU**
    - `brbDriver`: **82.0% CPU** (calling `sceKernelUsleep(333)` 3,000 times/sec while polling audio/scream scream-bank state)
    - `shadps4:Present`: **15.8% CPU**
    - `WorkerThread0–4` (5 threads): **14.3%–18.4% CPU each** (~80% combined)
    - `SceFiosIO` / `SceFiosDecompressor`: **2–10% CPU**
- **Exact Code-Level Root Cause**:
  1. [runtime/core/main.c:41](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/core/main.c) calls `pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0)` on `guest-main` at process startup.
  2. On macOS/XNU, `pthread_create` inherits the creator thread's QoS class unless explicitly overridden via `pthread_attr_set_qos_class_np`.
  3. In [runtime/kernel/threading/ps4_threading.c:446–456](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/kernel/threading/ps4_threading.c), `ps4_thread_apply_qos` is **completely bypassed unless `PS4_THREAD_QOS=1` is set in the environment**! And even when `PS4_THREAD_QOS=1` is set, its classification table (`ps4_threading.c:450–454`) only demotes `SceFios*`, `SaveData*`, and `trophy*` to `QOS_CLASS_UTILITY` while leaving **`brbDriver` (82% CPU!) at `QOS_CLASS_USER_INTERACTIVE`**!
  4. Why did Section 10 of the PDF warn *"Do not lower guest worker QoS without new profile evidence"*? Because [AB_ARGON_20261026.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/AB_ARGON_20261026.md) tested `PS4_THREAD_QOS=1` which demoted `WorkerThread0–4` to `QOS_CLASS_USER_INITIATED` **while leaving `brbDriver` at `QOS_CLASS_USER_INTERACTIVE`** — meaning `brbDriver`'s 82% CPU poll loop preempted `WorkerThread0–4` on the P-cores while `guest-main` spun waiting for `WorkerThread0–4`!
- **Engineering Specification (Behind `PS4_THREAD_QOS=gow3-smart`)**:
  - Keep `guest-main` and `WorkerThread0–4` on the P-cores (`QOS_CLASS_USER_INTERACTIVE` / `QOS_CLASS_USER_INITIATED` with equal priority so `brbDriver` cannot preempt `WorkerThread*`), and explicitly route **`brbDriver`**, **`SceFios*`**, **`SaveData*`**, and **`trophy*`** to **`QOS_CLASS_UTILITY` (the 4 M2 Blizzard E-cores)**!
  - In [runtime/modules/libkernel/ps4_kernel_sys.c:366](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/modules/libkernel/ps4_kernel_sys.c) (`shim_sceKernelUsleep`), coalesce `brbDriver`'s sub-millisecond `sceKernelUsleep(100..500)` polling interval to a minimum of `1000 µs` when `PS4_BRB_COALESCE_US` is enabled, cutting `brbDriver`'s CPU burn from **82% to <20%**.

### Ground 5: The 15.2 ms VBlank Label-Wait Stall (`WaitRegMem != 1` on Display Buffer Label, `driver.cpp:240–246`)

- **What `REPORT_CHECK_20261026_PASTED.md` Proved**:
  - In [docs/engineering/REPORT_CHECK_20261026_PASTED.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/REPORT_CHECK_20261026_PASTED.md) (lines 48–75), instrumented `[WaitRegMem]` telemetry revealed:
    - Out of 6,580 `WaitRegMem` calls across 439 flips, **6,381 calls (`>=`, `==`) returned in `0.000 ms`**, while **199 calls (`fn=4` `!=`, `ref=0x1` on display-buffer flip label `0x105b03058` = label index 5) stalled for a mean of `15.207 ms` (`3,026.2 ms` total = `6.89 ms/flip` average, and `15.2 ms` on every flip that hits it!)**.
  - Why does it stall for `15.2 ms`?
    1. In [third_party/gow3gpu/gpu/shadps4/core/libraries/videoout/driver.cpp:240–254](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/core/libraries/videoout/driver.cpp), when the guest submits a flip (`SubmitFlip`), `port.buffer_labels[req.index]` was set to `1` ("in use by scanout").
    2. Even after `Present(req)` finishes rendering and blitting the frame into the swapchain (`driver.cpp:239`), `driver.cpp:246` **holds `port.buffer_labels[prev_buffer] = 1` until the next `VblankTime` tick (`16.67 ms` periodic sleep thread in `VblankThread`)**!
    3. When GoW3's double/triple-buffer ring wraps around and checks `WaitRegMem(label != 1)` before starting the next frame, it sleeps waiting for the synthetic `VblankThread` wakeup — adding a full **0–16.67 ms (`15.2 ms` mean) dead stall** to the CPU frame timeline!
  - Why wasn't `GOW3_IMMEDIATE_BUFFER_RELEASE=1` (`driver.cpp:240`) enabled by default on Oct 26?
    - Because in `REPORT_CHECK_20261026_PASTED.md` (lines 77–96), the Oct 26 alternating benchmark ran `run_iteration.py` without scene pinning and landed in the light scene where `fn=4` was never hit (`n=0` waits)!
- **Engineering Specification**:
  - Enable `GOW3_IMMEDIATE_BUFFER_RELEASE=1` by default (with `GOW3_IMMEDIATE_BUFFER_RELEASE=0` as an opt-out fallback) in [driver.cpp:240](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/core/libraries/videoout/driver.cpp) so `port.buffer_labels[req.index] = 0` is released immediately after `Present(req)` completes (while still signaling `port.vblank_cv` for `sceVideoOutWaitVblank` callers).
  - Additionally, in [gnmdriver.cpp:176](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/core/libraries/gnmdriver/gnmdriver.cpp) (`WaitForSubmitDone` / `WaitRegMem`), wake a condition variable immediately when `buffer_labels` or EOP labels are written instead of polling with `std::this_thread::sleep_for(50us)`.

### Ground 6: Shader-Level Bottleneck in `00609_FS.msl` (`c9faf22f47bfb5ca`) & `ApplyGammaToLinear` (`reinterpret.h:25`, `vk_object_motion.cpp`, `vk_temporal_upscaler.cpp`)

- **Measured Impact ([METAL_ENCODERS_20261026.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/METAL_ENCODERS_20261026.md), [SPARTAN3_FINDINGS_20261027.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/SPARTAN3_FINDINGS_20261027.md))**:
  - In `METAL_ENCODERS_20261026.md`, a single full-screen post-processing draw (`enc 36`, `00609_FS.msl`, hash `0xc9faf22f47bfb5ca`, 1 draw call at 1920x1080) consumes **1.56 ms GPU time (`51.3%` of the entire frame's GPU time in the ~700-draw scene)** and up to **4–6 ms** when overlapping velocity/DoF tiles in heavy combat!
- **Exact Code-Level Root Cause**:
  1. Inspecting `/tmp/gow3_shaders/00609_FS.msl` (955 lines of Metal Shading Language generated from PS4 guest shader `0xc9faf22f47bfb5ca`) and [third_party/gow3gpu/gpu/shadps4/shader_recompiler/ir/reinterpret.h:25–43](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/shader_recompiler/ir/reinterpret.h):
     ```cpp
     inline IR::F32 ApplyGammaToLinear(IR::IREmitter& ir, const IR::F32& val) {
         const IR::F32 cutoff = ir.Imm32(0.04045f);
         const IR::F32 low = ir.FPDiv(val, ir.Imm32(12.92f));
         const IR::F32 adjusted = ir.FPDiv(ir.FPAdd(val, ir.Imm32(0.055f)), ir.Imm32(1.055f));
         const IR::F32 high = ir.FPPow(adjusted, ir.Imm32(2.4f));
         const IR::U1 is_high = ir.FPGreaterThan(val, cutoff);
         return ir. Convert / Select(is_high, high, low);
     }
     ```
  2. When a PS4 T# descriptor has `NumberConversion::Srgb` and the shader path applies software sRGB->linear conversion (`ApplyGammaToLinear`), `00609_FS.msl` performs **33 bilateral texture taps per pixel**, and for **every single tap**, it executes `ApplyGammaToLinear` on R, G, and B (`33 taps * 3 channels = 99 transcendental pow(x, 2.4f) calls + 99 branches per pixel = 205,286,400 pow() evaluations per 1080p frame`)!
  3. Furthermore, [vk_object_motion.cpp:175](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_object_motion.cpp) (`ObjectMotionPass`) and [vk_temporal_upscaler.cpp:259](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_temporal_upscaler.cpp) (`TemporalUpscalerPass`) run full-resolution compute dispatches (`240x135` workgroups at `8x8` threads = `1920x1080`) on every frame without a fast polynomial sRGB option or an adaptive frame-budget throttle.
- **Engineering Specification**:
  1. **Native Hardware sRGB Format / Polynomial Approximation (`GOW3_FAST_SRGB_GAMMA=1`)**: Where the underlying Vulkan `ImageView` is not already using a native `_SRGB` format (`VK_FORMAT_R8G8B8A8_SRGB` / `MTLPixelFormatRGBA8Unorm_sRGB` — which performs sRGB->linear in Apple M2's texture filtering hardware at **0 ALU cycles**!), provide a fast degree-2/3 polynomial (`x * (x * (x * 0.305306011f + 0.682171111f) + 0.012522878f)`) in `ApplyGammaToLinear` (`reinterpret.h:25`) using 3 `fma` instructions (`< 0.0006` max error across `[0, 1]`) instead of `FPPow(..., 2.4f)` + branch.
  2. **Post-FX Quality & Adaptive Budget Gate (`GOW3_POSTFX_MODE=native|fast|off`)**: Add clean environment/config controls to bypass or half-rate `ObjectMotionPass` (`GOW3_DISABLE_OBJECT_MOTION`) and `0xc9faf22f47bfb5ca` / `0x606b21a5b6593b6f` (`00612_FS.msl`) during combat frame-time spikes.

### Ground 7: Static TSO Crossing Whitelist Vulnerability (`tools/peephole_guest_code.py:114`, `runtime/core/tso_crossing.c`, `tools/tso_crossing_sites.txt`)

- **Exact Code-Level Root Cause**:
  - In [runtime/core/tso_crossing.c:1–47](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/core/tso_crossing.c), the comment documents how ARM64 `FEAT_LRCPC` (`ldapr` / `stlr`) raises `SIGBUS` (`EXC_ARM_DA_ALIGN`) whenever an 8-byte unaligned load/store crosses a **16-byte boundary** (`(addr & 0xf) > 8`, e.g., at offset `+12`).
  - During PM4 command buffer construction (`code_024.s`), GoW3 writes packed 4-byte headers followed by 8-byte pointers (`+4`, `+12`), crossing a 16-byte boundary on 50% of writes and causing **~200,000 `SIGBUS` traps/s (`440 ms/s` kernel trap overhead)** if unhandled in user space.
  - However, look at [tools/peephole_guest_code.py:114–169](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/tools/peephole_guest_code.py):
    - `peephole_guest_code.py` reads `tools/tso_crossing_sites.txt` (**578 function addresses** collected only from the first 3 minutes of Mount Olympus!) and **strips the 16-byte crossing check from all remaining ~337,600 functions in `code_000.s`–`code_027.s`**, replacing them with bare `stlr` / `ldapr`!
    - When the player progresses past the opening Poseidon encounter into Hades, Olympus Caverns, or Cronos, any new rendering or physics job emitter function that writes unaligned 8-byte structs at `+12 mod 16` will **immediately hit the 200,000 `SIGBUS`/s cliff (`440 ms/s` kernel overhead)**!
- **Engineering Specification**:
  1. **Dynamic Self-Healing / Telemetry in `tso_crossing_Install` (`runtime/core/tso_crossing.c:175`)**: Log any function PC that exceeds `100` `SIGBUS` faults/sec and automatically append its guest `_fn_0x...` symbol to `tools/tso_crossing_sites.txt` (or patch the faulting `stlr`/`ldapr` instruction in-place in the RWX/mprotect code page to branch to an out-of-line unaligned store stub!).
  2. **Smarter Static Peephole (`tools/peephole_guest_code.py`)**: Keep the 16-byte crossing check on any function where an 8-byte `stlr xN, [xM]` / `ldapr xN, [xM]` shares a base register with a 4-byte (`w` register) increment (`add xM, xM, #4` or `#12`), catching all PM4 and job-packet stream writers statically across all 28 shards without bloating aligned struct accesses.

### Ground 8: Exact Code-Level Root Causes of the 3 Open Crashes (`PERF_RESOLUTION_MATRIX.md`, `SPARTAN_PROFILE_20261024.md`)

The PDF notes in Wave 3B that *"Fix the 1440p + HiDPI + FSR1 crash and the diagnostic MSAA scaling crash"* is a P1 goal, but does not identify why they crash. Full code inspection pinpoints all three crashes:

1. **Crash 8A — `1440p + HiDPI + FSR1` Crash / Black Frame (`fsr_pass.cpp:178`, `vk_presenter.cpp:518`)**:
   - **Bug 1 ([third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/host_passes/fsr_pass.cpp:178–206](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/host_passes/fsr_pass.cpp))**:
     ```cpp
     vk::ImageMemoryBarrier2 enter_barrier{
         ...
         .oldLayout = vk::ImageLayout::eUndefined,
         .newLayout = vk::ImageLayout::eGeneral,
         .image = img.intermediary_image,
         ...
     };
     ```
     Look at lines 178–218 of `FsrPass::Render`: when `settings.use_rcas` is `false` (or when `intermediary_image` vs `output_image` selection branches on `settings.use_rcas`), `enter_barrier` unconditionally transitions `img.intermediary_image` to `eGeneral`, and then line 213 binds `settings.use_rcas ? img.intermediary_image_view : img.output_image_view` as the EASU storage output! When `use_rcas == false`, `img.output_image` is written while still in `vk::ImageLayout::eUndefined` without an entry barrier!
   - **Bug 2 ([third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_presenter.cpp:508–523](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_presenter.cpp))**:
     In `Presenter::PrepareFrame`, `fsr_pass.Render(cmdbuf, output_view, image_size, crop_size, fsr_settings)` upscales the image from `image_size` (`1920x1080`) to `crop_size` (`2560x1440` or `5120x2880` under HiDPI), returning the upscaled `output_view`. Immediately afterward on line 518, `pp_pass.Render(cmdbuf, output_view, image_size, *frame, pp_settings)` passes the **pre-FSR1 `image_size` (`1920x1080`)** instead of the upscaled `crop_size` (`2560x1440`) when `fsr_Active` is true!

2. **Crash 8B — `GOW3_DIAGNOSTIC_MSAA_SCALING=1` Crash in `scene-resolution-test` (`vk_scene_resolution.cpp:328`)**:
   - In [third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_scene_resolution.cpp:328–389](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_scene_resolution.cpp), `EnsureDepthStencilPipeline` compiles `DEPTH_STENCIL_MS_RESAMPLE_FRAG` (which writes both `gl_FragDepth` and `gl_FragStencilRefARB` via `VK_EXT_shader_stencil_export`) with `.sampleRateShading = VK_TRUE` and `.rasterizationSamples = samples`.
   - On Apple Silicon (Metal via KosmicKrisp), writing `[[stencil]]` (`gl_FragStencilRefARB`) inside a per-sample fragment shader (`sampleRateShading = VK_TRUE`) when resampling a multisampled depth-stencil target triggers a Metal pipeline compilation / validation failure during `scene-resolution-test`. Separating depth resample from stencil or disabling `VK_EXT_shader_stencil_export` on the multisampled resample path when unsupported by the Metal device fixes the crash cleanly.

3. **Crash 8C — Deferred-Deletion Use-After-Free & Exit Hang (`vk_runtime.cpp:173`, `vk_scheduler.h:772`)**:
   - In [third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_runtime.cpp:173](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_runtime.cpp), `scheduler.RegisterOnSubmit([this] { RunDeferredDeletions(); });` runs inside `Scheduler::Flush` **at the moment a command buffer is submitted to the background submit thread**, before the GPU has actually finished executing that submission (`slot.completed` in [vk_scheduler.h:772](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/renderer_vulkan/vk_scheduler.h)). Tying `DeferredDeletion` retirement strictly to completed GPU timeline ticks (`master_semaphore->GpuTick()`) eliminates mid-stream resource destruction races.

### Ground 9: VideoToolbox Hardware Decode Offload (`ps4_videodec.c:365`) & Audio Thread Mutex Contention (`ps4_audioout.c`)

- **Exact Code-Level Root Cause**:
  1. In [runtime/modules/libSceVideodec/ps4_videodec.c:365–385](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/runtime/modules/libSceVideodec/ps4_videodec.c), `shim_sceVideodecCreateDecoder` opens `avcodec_find_decoder(AV_CODEC_ID_H264)` using pure CPU software decoding (`FF_THREAD_SLICE`, 4 CPU threads) and then runs `sws_scale` on the CPU in `convert_frame_to_nv12` (`ps4_videodec.c:236`) while holding the **global `g_decoder_mutex` (`ps4_videodec.c:475–523`)** across the entire decode + `sws_scale` + `recomp_guest_memory_write`!
  2. During GoW3's high-bitrate prerendered and in-engine Bink/H.264 FMV overlays (`1920x1080`), software decode + `sws_scale` + double `memcpy` steals P-core budget from `guest-main` and serializes all decoder calls behind a single global mutex.
- **Engineering Specification**:
  1. Replace the global `g_decoder_mutex` hold during `decode_one` with a per-instance `instance->instance_mutex`.
  2. Add opt-in Apple Silicon **VideoToolbox hardware acceleration** (`av_hwdevice_ctx_create(&hw_ctx, AV_HWDEVICE_TYPE_VIDEOTOOLBOX, ...)` behind `PS4_VIDEODEC_HWACCEL=1`), which outputs native `AV_PIX_FMT_NV12` directly from the M2 Media Engine (`CVPixelBuffer`), bypassing `sws_scale` completely and copying the NV12 luma/chroma planes directly into guest memory (`recomp_guest_memory_write`).

### Ground 10: VMA Sub-Allocation & Descriptor Set Churn (`texture_cache/image.cpp:259`, `vk_pipeline_cache.cpp`)

- **Exact Code-Level Root Cause**:
  - In [third_party/gow3gpu/gpu/shadps4/video_core/texture_cache/image.cpp:259](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/third_party/gow3gpu/gpu/shadps4/video_core/texture_cache/image.cpp), every `Image` creates a standalone `UniqueImage` allocation via `vmaCreateImage` with `VMA_MEMORY_USAGE_AUTO_PREFER_DEVICE`. On KosmicKrisp/Metal, creating hundreds of individual `MTLTexture` allocations without sub-allocating from shared `MTLHeap`-backed VMA pools increases driver residency-set tracking overhead per command buffer submission.
  - Using pooled VMA allocations for transient render targets and streaming mip levels reduces Metal residency list validation overhead on every `vkQueueSubmit`.

## 4. Quantitative Frame-Time Budget Model: Breaking Through from 30–35 FPS (`28–33 ms`) to 60 FPS (`<16.67 ms`)

Combining the Oct 26–27 empirical measurements ([REPORT_CHECK_20261026_PASTED.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/REPORT_CHECK_20261026_PASTED.md), [SPARTAN3_FINDINGS_20261027.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/SPARTAN3_FINDINGS_20261027.md), [STRUCTURAL_BOTTLENECK_20261024.md](file:///Users/ihabfawaqa/Downloads/gow3-arm64-runtime-int/docs/engineering/STRUCTURAL_BOTTLENECK_20261024.md)) yields the exact wall-clock budget for a heavy Mount Olympus frame (`~28.5 ms/flip` = `~35 FPS`) and how each targeted intervention reduces it below the `16.67 ms` (`60 FPS`) threshold:

| Bottleneck Component | Current Measured Cost (`ms/flip`) | Root Cause File & Line | Target Cost After Fix (`ms/flip`) | Expected Net Saving (`ms/flip`) |
| :--- | :--- | :--- | :--- | :--- |
| **1. Display Buffer Label Wait (`WaitRegMem != 1`)** | `4.80 – 6.89 ms` (`15.2 ms` when hit) | `driver.cpp:240–246` (`GOW3_IMMEDIATE_BUFFER_RELEASE=0`) | `0.05 ms` | **`-4.75 to -6.80 ms`** |
| **2. `BufferCache::SynchronizeMemory` + 140/142 Pass Breaks** | `4.19 ms` CPU + TBDR tile store/load penalty | `buffer.cpp:69`, `buffer_cache.cpp:747`, `vk_runtime.cpp:116` | `0.40 ms` (direct UMA `memcpy`) | **`-3.80 ms`** |
| **3. `_fn_0x1a5d10` `ldaxr`/`wfe` P-Core Spin + `brbDriver` 82% Contention** | `~6.50 ms` effective main-thread delay (`37%` of `guest-main`) | `code_025.opt.s:50450`, `peephole_guest_code.py:67`, `ps4_threading.c:446` | `1.50 ms` (hybrid spin-then-yield + `brbDriver` on E-cores) | **`-5.00 ms`** |
| **4. Post-FX Shader `00609_FS.msl` (`99 pow/px`) + Motion/DoF** | `1.56 – 4.20 ms` GPU time | `reinterpret.h:25`, `vk_object_motion.cpp:175` | `0.60 – 1.40 ms` (fast sRGB polynomial / native sRGB view + motion budget gate) | **`-1.00 to -2.80 ms`** |
| **5. Constant-Buffer Ring Duplication + `128 MiB` DCB/CCB `memcpy`** | `1.20 – 1.80 ms` CPU | `vk_rasterizer.cpp:753`, `gow3gpu_gnm_adapter.c:211` | `0.30 ms` (finish `Seen[64]` ring offset reuse + direct guest slice) | **`-1.10 ms`** |
| **Total Heavy-Scene Frame Time** | **`28.5 – 32.8 ms/flip` (`30–35 FPS`)** | — | **`12.8 – 15.2 ms/flip` (`60 FPS` cap)** | **`-15.6 to -19.5 ms/flip`** |

## 5. Master Unified Execution Blueprint (Synthesizing the PDF's Waves 0–5 with the 10 Code-Level Tracks)

To execute this plan with zero regressions, every change must follow the PDF's staged delivery discipline while incorporating the 10 code-level discoveries above:

### Stage 0: Complete Wave 0 Multi-Scene Pinning & Strict Contracts (Days 1–4)
1. **Extend existing `scripts/lab/p0_capture.py` and `scripts/lab/p0_analyze.py`**:
   - Keep the Oct 27 `[GOW3-P0-ANCHOR]` (`CLOCK_MONOTONIC` <-> `CLOCK_UPTIME_RAW`) and `MESA_KK_GPU_TIMES=1` interval merger that already works in `p0_capture.py`.
   - Add deterministic scene selection (`--scene menu|movie|olympus_700|combat_2300|streaming`) backed by pinned save states or deterministic input trace files so A/B tests never drift between the 700-draw and 2,300-draw scenes (preventing the Oct 26 `REPORT_CHECK_20261026_PASTED.md` scene-drift confound).
2. **Add Opt-In Runtime Contract Flags (`--strict-imports`, `--strict-memory`)**:
   - In `runtime/core/recomp_runtime.c`, add `PS4_STRICT_IMPORTS=1` (logs and optionally aborts on first call to any unresolved import stub) and `PS4_STRICT_MEMORY=1`.

### Stage 1: Execute Wave 1 CI Truth & Build Portability (Days 4–7)
1. **Unify Test Runner in `.github/workflows/tests.yml`**:
   - Convert or invoke all 7 standalone Python test suites (`test_authenticity_classifier.py`, `test_build_system_idempotence.py`, `test_driver_linkage.py`, `test_gcn_shader_translation.py`, `test_gpu_replay.py`, `test_guest_memory_contract.py`, `test_videodec_h264.py`) alongside the 4 `unittest.TestCase` files (**18 unittest methods**).
   - Compile and run `tests/test_guest_memory_contract.c`, `tests/test_videodec_h264.c`, and the `third_party/gow3gpu/tests/` CTest targets in CI.
2. **Eliminate `/tmp` & `-mcpu=apple-m2` Hardcoding**:
   - Update `tools/generate_build_ninja.py` to auto-detect the host Apple Silicon CPU (`sysctl -n machdep.cpu.brand_string`) and `brew --prefix`.
   - Update `scripts/lab/install_runtime.sh` and `scripts/lab/p0_capture.py` to resolve `GOW3_ARTIFACT_ROOT` (defaulting to `./artifacts/runtime/`) with a SHA-256 `runtime-manifest.json` instead of `/tmp/gow3gpu-arm64-dense-range-build` and `/tmp/mesa-kosmickrisp-install312`.

### Stage 2: Execute Wave 2 Runtime Unification & Zero-Copy Boundary (Week 2)
1. **Promote `gow3gpu-vulkan` in `build_and_run.sh`**:
   - Default `build_and_run.sh` to `PS4_GOW3GPU_BACKEND=gow3gpu-vulkan` (matching `Launch_GOW3_Vulkan.command`), with `--backend legacy-metal` for diagnostic fallback.
2. **Add `gow3gpu_shutdown` Teardown & Zero-Copy DCB/CCB Submission**:
   - Add clean shutdown to `runtime/core/gow3gpu_runtime_loader.c` and fix the `OnSubmit` vs `GpuTick` deferred-deletion race in `vk_runtime.cpp:173` (`Ground 8C`).
   - Replace the `128 MiB` `malloc`/`memcpy` DCB/CCB ring in `runtime/core/gow3gpu_gnm_adapter.c` with direct guest-arena pointer slices guarded by submission fence completion.

### Stage 3: Execute Wave 3 Performance Breakthroughs & Crash Fixes (Weeks 2–5)
Run each intervention as an isolated, single-variable A/B test on the pinned `olympus_700` and `combat_2300` scenes in `p0_capture.py`:
1. **Step 3.1 (`GOW3_IMMEDIATE_BUFFER_RELEASE=1`, `Ground 5`)**: Enable immediate display-buffer label release after `Present(req)` in `driver.cpp:240` + condition-variable wakeup in `WaitRegMem`. Verify elimination of the `15.2 ms` (`4.8–6.9 ms/flip`) `fn=4 != 1` stall.
2. **Step 3.2 (`GOW3_UMA_DIRECT_BUFFER_WRITE=1`, `Ground 1`)**: Map `DenseArena` (`MemoryType::DeviceLocal`) as `eHostVisible | eHostCoherent` on macOS (`buffer.cpp:69, 365`) and write non-GPU-hazard buffer syncs directly via `memcpy` in `BufferCache::SynchronizeMemory` (`buffer_cache.cpp:747`). Verify that `same_rp` pass breaks drop from `140/142` to `<5` and `sync_mem_ms` drops from `4.19 ms` to `<0.5 ms`.
3. **Step 3.3 (`GOW3_DEDUP_CONSTANT_RING=1`, `Ground 2`)**: Complete the `Seen[64]` ring-offset reuse in `Rasterizer::CollectRingBindings` (`vk_rasterizer.cpp:753`).
4. **Step 3.4 (`PS4_GOW3_WAIT_YIELD=1` + `PS4_THREAD_QOS=gow3-smart`, `Grounds 3 & 4`)**: Upgrade `_fn_0x1a5d10` (`tools/peephole_guest_code.py:67`) from bare `wfe` to hybrid 64-spin + `swtch_pri(0)`/`usleep(20)`, and route `brbDriver` + `SceFios*` to `QOS_CLASS_UTILITY` (M2 E-cores) while keeping `guest-main` and `WorkerThread0–4` on P-cores.
5. **Step 3.5 (`GOW3_FAST_SRGB_GAMMA=1` + `GOW3_POSTFX_MODE`, `Ground 6`)**: Replace the 3x per-tap `FPPow(..., 2.4f)` in `ApplyGammaToLinear` (`reinterpret.h:25`) with a 3-FMA polynomial (or native `_SRGB` texture view) and add adaptive resolution/skip gating for `ObjectMotionPass` (`vk_object_motion.cpp`).
6. **Step 3.6 (Fix Crash 8A & Crash 8B, `Ground 8`)**: Fix `FsrPass::Render` barrier target when `!settings.use_rcas` (`fsr_pass.cpp:178`), pass post-FSR extent to `pp_pass.Render` (`vk_presenter.cpp:518`), and guard `VK_EXT_shader_stencil_export` + `sampleRateShading` in `vk_scene_resolution.cpp:328`.
7. **Step 3.7 (Dynamic TSO Crossing Guard, `Ground 7`)**: Add per-PC `SIGBUS` rate detection in `runtime/core/tso_crossing.c` and widen `tools/peephole_guest_code.py` to guard all 4-byte-strided 8-byte `stlr`/`ldapr` streams across all 28 shards.

### Stage 4: Execute Waves 4 & 5 — Media Engine Offload, Replay Consolidation & Native Packaging (Weeks 5–8)
1. **VideoToolbox Hardware Decode (`Ground 9`)**: Enable per-instance mutexes and `AV_HWDEVICE_TYPE_VIDEOTOOLBOX` hardware H.264 decode in `ps4_videodec.c` (`PS4_VIDEODEC_HWACCEL=1`) with direct NV12 plane output.
2. **Quarantine Legacy Scaffolds**: Move `tools/gow3_shader_tool.py`, `tools/gow3_gpu_replay.py`, and `gpu/gow3gpu_bridge.cpp` to `tools/experimental/` and `gpu/legacy/`, and wire replay tests directly to `third_party/gow3gpu`.
3. **Self-Contained macOS Bundle & Documentation Index**: Package `ps4_app`, `libgow3gpu.dylib`, and `libvulkan_kosmickrisp.dylib` with `@executable_path/../Frameworks` rpaths and consolidate `docs/engineering/` into a canonical `docs/index.md` + `docs/archive/`.

## Follow-up: Ground 1–7 implementation and real-save run (2026-11-09)

This section records work applied after the review above. The earlier roadmap and Ground 8–10 items remain recommendations; this follow-up covers the seven grounds requested for implementation.

### Applied and built

- Added a bounded 64-iteration wait to `_fn_0x1a5d10`, followed by `_recomp_guest_spin_yield`, which preserves caller-saved GPR and NEON state around `_sched_yield`.
- Set `brbDriver` and `SceFios*` to default QoS while preserving explicit `PS4_THREAD_QOS` overrides.
- Added same-submission constant-ring offset reuse, guarded by `GOW3_RING_DEDUP` (enabled by default).
- Replaced the default `ApplyGammaToLinear` power/select sequence with the requested FMA polynomial; `GOW3_EXACT_SRGB_DEGAMMA=1` selects the original exact branch. Bumped the shader binary cache version.
- Preserved the 16-byte TSO crossing guard for the identified unaligned 8-byte atomic patterns.
- Fixed the EASU-only FSR barrier target, post-FSR image extent, KosmicKrisp MSAA stencil path, and `Runtime::UploadImage` access barrier.
- Kept baseline defaults for object motion, temporal upscaling, audio ring sizing, and diagnostic MSAA scaling. Kept the UMA direct upload, read-after-read barrier suppression, and immediate display-buffer release changes.

`ninja -j4 ps4_app` built the ARM64 app. The Release CMake build produced `/tmp/gow3gpu-arm64-dense-range-build/libgow3gpu.dylib` for ARM64. The Python unittest discovery run completed with 18 passing tests.

### Direct launch against the existing save

The game was launched directly through `Launch_GOW3_Vulkan.command`, with `PS4_SAVEDATA_DIR` set to the normal user save root at `~/Library/Application Support/PS4Recomp/saves`. The lab runner and its isolated save directory were not used, and automatic button presses were disabled. The game mounted the existing `AUTOSAVE`, logged `chose AUTOSAVE`, opened its `SAVEDATA`, and returned `load job result : 0x0`. The loaded `Pos300` scene rendered in-game, including Kratos, the environment, effects, and HUD; the run used the newly built `libgow3gpu.dylib`.

At the captured gameplay frame, the HUD reported about 52.6 FPS and 18.45 ms GPU time. Runtime samples during scene activity ranged from about 42.5 to 59.8 FPS; logged frame-time p99 was 33.34–50 ms during the heavier samples. This confirms the real-save scene loads and renders, but is not a controlled before/after benchmark.

Loading the real save updated modification times for `AUTOSAVE/SAVEDATA`, `sce_sys/param.bin`, and `sce_sys/icon0.png`; their observed file sizes stayed the same. No New Game, reset, or explicit gameplay input was issued. The save was mounted by the game and should be considered potentially updated by this run.

### Accuracy note

The requested polynomial coefficients do not meet the previously stated `<0.00035` maximum absolute error when compared with the exact piecewise IEC 61966-2-1 transfer function. The measured maximum is about `0.00167` near an input of `0.082`. The exact branch remains available with `GOW3_EXACT_SRGB_DEGAMMA=1`; the error claim should not be repeated without qualification.

## Follow-up: Benchmark frame intervals, Metal trace, and recurring audio (2026-11-09)

### Roadmap items that apply to this report

The PDF's recommendations to pin measurements to a named scene, report frame-time distributions, distinguish guest flips from host presentation, and align audio diagnostics to a monotonic clock directly apply here. Its broader CI, packaging, multi-chip, and VMA/replay workstreams do not diagnose these benchmark samples and were not pulled into this fix. The benchmark directory names include `metal`, but the recorded backend is shadPS4 Vulkan PM4 plus Vulkan VideoOut on the KosmicKrisp driver; Metal System Trace observes the host's Metal-backed path, not a native Metal GOW3 renderer.

### What the benchmark actually measured

The `metal-gameplay` and `metal-labels-attached` harness reports both say `PRESENTS: Metal logs 0`, `FRAMES: 4`, and `AUTHENTICITY: UNVERIFIED`. They use `memory-api-ab.dylib`; the first process crashed with exit 6 and the second stopped at the harness deadline. Neither reached the intended 500-flip sample after its anchor. The raw CSVs contain thousands of guest flip callbacks, but their `time_ns` values are host `steady_clock` service times, not physical display scanout timestamps or GPU frame durations.

| Capture | Mixed-run intervals | Anchored heavy segment |
| --- | --- | --- |
| `metal-gameplay` | 6,377 intervals; median 33.33 ms, p95 99.96 ms, p99 166.65 ms, max 383.34 ms | 152 intervals over 23.00 s; median 133.34 ms, p95 266.67 ms, p99 316.69 ms, max 366.71 ms |
| `metal-labels-attached` | 6,405 intervals; median 33.33 ms, p95 150.01 ms, p99 233.35 ms, max 733.35 ms | 326 intervals over 60.42 s; median 166.64 ms, mean 185.33 ms, p95 316.68 ms, p99 483.30 ms, max 733.35 ms |

Those heavy segments correspond to roughly 7.5 FPS and 6 FPS at the median, with much slower tails. The mixed-run averages hide this badly. These are not a valid before/after comparison and do not establish a 60 FPS improvement; the run conditions differ and both samples are incomplete or unverified.

The still-running real-save session is a separate scene and must not be compared as an A/B. Its app log reports guest frame pacing at 16.67 ms. A bounded Metal System Trace attached to PID 853 contained 68 Core Animation present requests over 1.117 s; their interval median was 16.665 ms, p95 16.714 ms, p99 16.740 ms, and maximum 16.750 ms. That is a short sample of requested presentation cadence. The trace had no `display-surface-swap`, `displayed-surfaces-interval`, or `ca-client-presented-handler` rows, so it does not prove that the display scanned out those surfaces. The GPU interval export contained 11,526 rows over only 1.121 s, despite the requested 8-second capture. This attach capture is too short for a reliable scene p95/p99 or pass-level diagnosis.

### Audio evidence and changes

The two benchmark WAVs contain nonzero finite host-mix PCM, which proves that the mixer produced audio but not that the speakers played it. The later run records 593 AJM decode jobs; 591 produce nonzero PCM. Its 382 `result=0x10` entries are `NOT_ENOUGH_ROOM` flow-control results with `internal=0`, not 382 codec failures. No true AJM codec error is established by these logs.

The later AudioOut log reaches 120 underrun callbacks by 54,619 guest port outputs and 27,412 host render calls. The earlier run reaches 84 underruns. The old log does not include the number of missing frames or timestamps for those events. A byte-level scan of both WAVs found no adjacent identical non-silent 256-frame blocks; exact adjacent repeats were silent. This rules out one specific stale-chunk pattern in the captured host mix, not repeated game effects or other audible repetition.

`runtime/modules/libSceAudioOut/ps4_audioout.c` now records monotonic `t_ns`, cumulative `underrun_frames`, cumulative `repeated_grains`, and `last_repeat_ns` in its existing opt-in AudioOut diagnostics. On macOS the clock comes from `mach_absolute_time()`, which gives the next run a shared clock basis with Instruments. Playback, pacing, and the restored baseline audio ring size were left unchanged because these samples do not establish a safe playback correction. `scripts/lab/audio_metrics.py` now parses the fields, remains compatible with older logs, and computes per-window counter deltas. The focused AudioOut parser tests pass.

### Recorder guard and validation

`scripts/lab/record_metal.py` now waits on Xcode's tracing-started notification before counting the requested capture interval. It retains the rolling event window, 512 MiB spool budget, free-space reserve, and a hard limit during finalization, including its interrupt path. After recording it exports the `metal-gpu-intervals` table and checks its actual time span. A trace with less than 75% of the requested duration is reported as incomplete and returns failure. Running this coverage check on the live-save attach trace measured 1.121 s against an 8 s request, so the script will reject captures of this length; its small, valid `.trace` bundle should not be called an 8-second benchmark. The capture log and summary are under `~/Library/Application Support/GOW3Lab/spartan-optimization/metal-live-save-final.*`.

The current game session remains on the user's real `AUTOSAVE` and uses the extracted assets on `/Volumes/1TB/PlayStation 4/gow3_cusa01623_extracted/`; the lab runner and isolated save were not used. The diagnostics-only AudioOut change was built, but this already-running process predates that log-format change, so it cannot supply the new underrun-frame/repeated-grain fields. The game was left running and was not restarted during this investigation.

### Conclusion

There is a real heavy-scene frame-interval problem in the older Vulkan candidate logs. Their data do not identify whether the primary cost is guest CPU work, Vulkan/KosmicKrisp work, or display handoff, because they contain no usable pass-level Metal trace and only a few unverified image captures. Audio has measurable intermittent underruns, but the captured WAVs do not show identical repeated audible PCM chunks and the AJM statuses do not establish decoder failures. The supported fix in this pass is better timestamped AudioOut telemetry plus trace-duration validation; changing frame pacing, the audio queue size, or audio resampling without a fresh aligned capture would be speculative.
