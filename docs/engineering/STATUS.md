# Engineering status

Updated: 2026-10-23. Primary branch: `luna/operation-spartan`. Isolated GPU experiment: `/Users/ihabfawaqa/Downloads/gow3-arm64-gpu-import`, branch `luna/gow3gpu-integration`. No remote is configured. Game assets and run artifacts remain outside Git.

## Current state

| Area | Status | Evidence |
|---|---|---|
| Highest graphics milestone | **G2 user-reported; not automated** | User reports the Sony and Santa Monica splashes display correctly. Current bounded internal capture did not verify them and ended on black. No accepted recognizable post-splash frame. |
| Active production renderer | **native Metal** | `sceGnmSubmitCommandBuffers` routes to `ps4_gnm_metal_process_command_buffers`; VideoOut presents through `ps4_gnm_metal_present`. The shadPS4 GPU remains isolated and has no live GNM caller. |
| Build graph / ARM64 executable | **PASS** | Source-driven Ninja generation is deterministic; clean and incremental build checks passed; `ps4_app` is Mach-O arm64. |
| Test laboratory | **PARTIAL** | Post-memory-change bounded smoke captured 42 internal frames and partial draw/resource evidence. Artifacts: `~/Library/Application Support/GOW3Lab/runs/run_20261023_131135_972782`. The latest frame is all black; one frame is nontrivial but unverified. The captured largest draw now translates through the pinned GCN frontend; both SPIR-V modules pass structural Vulkan 1.3 validation and both MSL outputs compile to AIR. The first unsupported host shim is `shim_sceVideodecQueryResourceInfo`. |
| Captured shader frontend | **PARTIAL** | Actual captured pair: VS 165 DWORDs / 2 blocks / 3 buffers / fetch shader; PS 7 DWORDs / 2 blocks. Capture inputs are generated from the capture manifest and SHA-256 checked. SPIR-V validates with `spirv-val --target-env vulkan1.3`; SPIRV-Cross MSL and Apple Metal AIR compilation pass. This does not test device feature availability, Vulkan pipeline creation, descriptor correctness, or shader output. |
| Captured geometry inputs | **PARTIAL** | Hash-checked input audit parses the selected DCB packet and vertex descriptors. The draw is a 2,424-index triangle list with base vertex 0; all 512 referenced indices fit the 862-record float3 position descriptor and all referenced positions are finite. Report: `run_20261023_131135_972782/gpu-captures/geometry-analysis.json`. Vertex shader execution and screen-space geometry remain untested. |
| GoW3 GPU source | **PASS standalone compile; isolated** | Exact candidate source and pinned dependencies compile/link as `/tmp/gow3_gpu_import_cmake/libgow3gpu.dylib`, Mach-O arm64. The three alias/depth/blend regressions pass. Native macOS/ARM64 port, probes, and five exact dependency gitlinks are committed on isolated branch `luna/gow3gpu-integration` at `342f841` (after source import `d003e97`). |
| C ABI registration smoke | **PASS with test-only callbacks** | `gow3gpu_register_kernel` registered 43 symbols; known `sceKernelCreateEqueue` NID resolved; unknown NID returned 0. This is not real host-memory integration and does not call `gow3gpu_init`. |
| GPU init/teardown lifecycle | **NOT TESTED** | `gow3gpu_init` constructs the presenter through GNM registration; MoltenVK fails required device features. Candidate ABI has no shutdown export and detaches the window thread, whose close handler calls `_Exit(0)`. |
| Primary guest-memory contract | **PARTIAL** | Added checked read/write leases, extent snapshots and locked protection updates. Synthetic tests pass for image and dynamic memory, free/read-only ranges, adjacent extents, shared aliases, lock ownership, write invalidation and overflow. The app's old raw accesses and imported renderer are not yet converted to use these APIs. |
| Host callback / imported guest-memory bridge | **BLOCKED** | Standalone dylib has 14 undefined `runtime_*` callbacks/globals. Imported shadPS4 code still directly casts `VAddr` values to host pointers, including sparse upload reads and texture/buffer/rasterizer paths. Test-only smoke stubs are not linked into the game. |
| GNM import ABI routing | **BLOCKED** | Primary generated imports call `shim_* (GuestContext*)`; imported GPU exposes a scoped-NID resolver returning PS4_SYSV function pointers. No primary call site invokes the resolver or translates between those interfaces. |
| Vulkan/M2 | **PARTIAL; renderer incompatible** | MoltenVK 1.4.2 on Apple M2 passes diagnostic presentation, push-descriptor compute/storage-image readback, offscreen readback, shared-allocation image alias, and UNORM/sRGB view workloads. Core `robustBufferAccess=true`, but required `robustBufferAccess2=false` and `nullDescriptor=false`; strict `vkCreateDevice` returns `VK_ERROR_FEATURE_NOT_PRESENT`. D16S8/D24S8 images are unsupported; D32S8 creation succeeds and the candidate has a D16S8-to-D32S8 fallback whose game semantics remain unverified. |
| macOS instance setup | **Local patch builds** | The pinned source as imported fails `vkCreateInstance` on MoltenVK because it omits portability enumeration. The isolated branch now conditionally requests `VK_KHR_portability_enumeration`/flag and enables advertised `VK_KHR_portability_subset`. Device features remain blocked. |
| KosmicKrisp | **NOT TESTED; unavailable** | No installed driver/SDK found. The checksum-verified LunarG SDK installer crashed in its macOS accessibility bridge before component selection; license flow was not bypassed. |
| Recognizable post-splash frame | **NOT ACHIEVED** | No captured frame is accepted as recognizable GoW3 output. |

## Gate summary

| Gate | Status | Next evidence needed |
|---|---|---|
| M0 protected baseline and deterministic ARM64 builds | **PASS** | Done: clean build, incremental edit/revert, generator stability, and architecture verification. |
| M1 splash and first-broken-frame regression | **PARTIAL** | Internal capture exists; automate logo/screen verification and retain the first subsequent bad submission. |
| M2 standalone native GoW3/shadPS4 GPU build | **PASS** | Full CMake target compiled and linked arm64; source lifecycle remains a separate untested integration need. |
| M3 host Vulkan feature/workload probe | **PARTIAL** | MoltenVK diagnostic workloads pass, but required robustness features fail. Test KosmicKrisp when available and investigate a host-side standards-correct workaround only if it preserves renderer semantics. |
| M4 real guest GPU submissions through shadPS4 | **FAIL** | Active GNM call graph still goes to Metal. Imported resolver returns PS4_SYSV functions, while generated app imports use `GuestContext*` shims; no adapter/call site exists. |
| M5 guest memory, page faults, EOP and event queues | **PARTIAL / BLOCKED** | The primary checked guest-memory lease and extent API passes synthetic tests. The imported renderer still bypasses it and retains 14 unresolved runtime callbacks, so GPU page faults, GPU writes, EOP and equeue completion are not integrated. |
| M6 shader/texture validation | **PARTIAL** | One real captured draw's shader pair passes the isolated GCN→SPIR-V→MSL→Metal AIR path and Vulkan 1.3 structural validation. Exact capture inputs are hash/size checked. No Vulkan pipeline, guest descriptor decode, texture upload/sample, or shader output has been validated. |
| M7 deterministic GPU replay | **NOT TESTED** | No complete guest workload capture/replay exists. |
| M8–M9 geometry, texture and multipass correctness | **NOT TESTED** | The captured input audit rules out an out-of-range index/position descriptor in one draw, but no vertex shader output, texture sampling, attachment transition, or complete pass has been replayed. |
| M10 repeatable recognizable post-splash imagery | **FAIL** | No recognizable image verified. |
| M11–M14 audio/video, menu/input, gameplay and sustained performance | **NOT TESTED** | Follow graphics correctness and successful runtime integration. |

Overall: **PARTIAL**. A native standalone GPU library and host feature evidence are meaningful progress, but production rendering remains Metal and game correctness is not achieved.
