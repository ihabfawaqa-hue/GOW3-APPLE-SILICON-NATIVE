# Test matrix

Updated: 2026-10-23. Status values are evidence-based; **NOT TESTED** is not a pass.

| Gate | Test | Status | Evidence / remaining work |
|---|---|---|---|
| M0 | Existing executable architecture | **PASS** | `file` and `lipo -info ps4_app` report Mach-O arm64. |
| M0 | Source-driven Ninja graph regeneration | **PASS** | Two consecutive generations produced SHA-256 `7a844db1e8d091d830eba76a6bcf61fb083a8300d8a4430cb5049e80a816066b`; build-graph tests verify unique outputs, language rules, and Ninja parsing. |
| M0 | ARM64 link after regeneration | **PASS** | `ninja -j4 ps4_app` completed as a link-only step; `file ps4_app` and `lipo -info ps4_app` both confirm arm64. |
| M0 | Incremental build after a source edit | **PASS** | In `/Users/ihabfawaqa/Downloads/gow3-arm64-clean-gate`, appending and restoring a comment in `runtime/kernel/syscalls/ps4_syscalls.c` rebuilt only that C object and `ps4_app` each time. Final source tree was clean. |
| M0 | Isolated clean build | **PASS** | Detached worktree compiled and linked from clean objects with four jobs; 125 machine-local generated build inputs were symlinked read-only from the protected tree. Final `file`/`lipo` result: arm64. |
| M1 | Sony and Santa Monica splash rendering | **PARTIAL** | User-reported baseline; internal reference captures are not yet verified. |
| M1 | Bounded smoke run and internal capture | **PARTIAL** | Post-memory-change command `python3 scripts/lab/iterate.py --mode smoke --runtime-seconds 45 --no-progress-seconds 25 --max-log-mb 32 --max-capture-mb 512` completed at deadline; 42 frames and a partial draw snapshot were saved at `~/Library/Application Support/GOW3Lab/runs/run_20261023_131135_972782`. Latest frame was all black; the run first reported unimplemented `shim_sceVideodecQueryResourceInfo`. Both reported splash screens remain unverified by this capture. |
| M2 | GoW3 image-alias regression | **PASS** | Upstream `tests/test_aliasing.cpp`, compiled with `aliasing.cpp` and `host_compatibility.cpp` using native `clang++ -std=c++23`; output `aliasing-test: OK`; binary is Mach-O arm64. |
| M2 | GoW3 scaled MIN/MAX blend regression | **PASS** | Upstream `tests/test_blend_rewrite.cpp`, native arm64 C++23; output `blend-rewrite-test: OK`. |
| M2 | GoW3 effective depth/stencil regression | **PASS** | Upstream `tests/test_depth_stencil_state.cpp`, native arm64 C++23; output `depth-stencil-state-test: OK`. |
| M2 | Full GoW3/shadPS4 video core on ARM64 | **PASS** | Isolated CMake target compiled all GPU translation units and linked `libgow3gpu.dylib`; `file`/`lipo` report arm64. Platform and ARM64 adaptations are recorded in the isolated import manifest. |
| M2 | GoW3 image alias, depth/stencil, and blend regressions | **PASS** | All three upstream CPU-side tests rerun on imported source with native clang C++23; each reports `OK` and produces Mach-O arm64. |
| M2 | C ABI load and kernel NID registration | **PASS, limited** | Test-only loader/stubs call `gow3gpu_register_kernel`; 43 symbols register, `D0OdFMjp46I` resolves, unknown NID returns zero. Does not model guest memory or call GPU init. |
| M2 | Real renderer init and teardown | **NOT TESTED** | Candidate init constructs Presenter/Vulkan; the M2 fails required Vulkan features. Candidate C ABI has no shutdown export and its window close path calls `_Exit(0)`. |
| M2 | Host callback contract against primary runtime | **BLOCKED** | `nm -u` reports 14 required runtime callbacks/globals absent from the primary runtime. Test stubs are not linked into `ps4_app`. |
| M3 | KosmicKrisp Vulkan feature/workload probe | **NOT TESTED** | Not installed. Verified SDK installer crashed before component selection; no license flow was bypassed. |
| M3 | MoltenVK comparison probe | **PARTIAL** | Apple M2 / MoltenVK 1.4.2 / API 1.3.357. Core `robustBufferAccess=true`, but `robustBufferAccess2` and `nullDescriptor` are missing; strict renderer device creation returns `VK_ERROR_FEATURE_NOT_PRESENT`. A supported-feature diagnostic device passes swapchain present, push-descriptor compute with storage-image readback, offscreen clear/readback, shared-allocation image alias, and UNORM/sRGB reinterpretation. D16S8 and D24S8 unsupported; D32S8 supported and is the candidate's fallback for unsupported D16S8, not yet validated on guest resources. JSON verdict PARTIAL and process exits 1. |
| M3 | Pinned source macOS instance policy | **FAIL before local patch; patched build PASS** | Unpatched policy reproduces `vkCreateInstance: VK_ERROR_INCOMPATIBLE_DRIVER` because portability enumeration is omitted. Local Apple patch requests the portability extension/flag and enables advertised portability subset; device then enumerates but remains blocked by required features. |
| M4 | Guest GNM submission reaches shadPS4 GPU | **FAIL** | `shim_sceGnmSubmitCommandBuffers(GuestContext*)` calls the active Metal implementation. The imported `gow3gpu_resolve(scoped_nid)` has no caller in the primary runtime and returns a different PS4_SYSV ABI. |
| M5 | Primary guest-memory lease contract | **PASS, synthetic** | `python3 tests/test_guest_memory_contract.py` passes image and committed/free/read-only ranges, adjacent extents, shared-page aliases, lock ownership, CPU-write invalidation notification, null/zero-length, and overflow cases. Leases hold direct-memory then VM locks; VM free holds the direct-memory lock through alias detachment and extent release. Imported-GPU adoption remains untested. |
| M5 | Imported GPU guest-memory access | **BLOCKED** | Candidate source still directly dereferences `VAddr` in sparse copy and texture/buffer/rasterizer paths; it does not use the primary lease API. Its 14 runtime callbacks/globals remain unresolved. |
| M5 | Host callback contract, page faults, EOP and equeues | **BLOCKED** | Fourteen imported `runtime_*` symbols/globals are unresolved; no integrated GPU memory/completion contract. |
| M6 | Shader/texture correctness against captured guest resources | **NOT TESTED** | Existing texture and shader probes are incomplete and not full render tests. |
| M7 | Deterministic GPU replay | **NOT TESTED** | Current utility decodes synthetic PM4 packet structure only. |
| M8–M9 | Correct geometry, textures, multipass composition | **NOT TESTED** | No validated guest GPU replay or trusted image comparison. |
| M10 | Recognizable post-splash image | **FAIL** | Latest bounded run capture is an all-black frame; no recognizable image is verified. |
| M11–M14 | Audio/video, input, gameplay, performance | **NOT TESTED** | Must follow graphics correctness. |

Available local fixture tests are diagnostic tools; a synthetic descriptor, packet, or shader fixture does not prove game rendering.
