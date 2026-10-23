# Engineering decisions

Updated: 2026-10-23.

| Decision | Rationale | Status |
|---|---|---|
| Preserve the existing native ARM64 CPU/runtime. | The current binary runs natively on Apple Silicon and reaches the opening sequence. | Active |
| Make the GoW3-adapted shadPS4 video core the target production GPU owner. | Exact candidate commit `b907d8a9f2324ba5f514fbfe7de803e027c6ca26`, shadPS4 base `b4e7ae776071ceb1dd35004577a8719481e1d258`; three required game-specific regressions pass, and full standalone CMake target now builds arm64 in an isolated worktree. | Approved; standalone build passed; runtime integration pending |
| Keep custom Metal as a diagnostic comparison backend. | Its current PM4 and texture path produces corrupted geometry and textures; it is not a correctness oracle. | Active |
| Do not route through the existing `gow3gpu_bridge.cpp` as-is. | It is a placeholder with fabricated NIDs, no runtime callers, an in-memory map that does not own guest memory, and forwarding back to Metal. | Active |
| Keep the vendored shadPS4 shader recompiler separate from the full GPU backend. | Its GCN-to-SPIR-V frontend can be useful, but its current MSL integration cannot replace the Vulkan GPU resource and synchronization layers. | Active |
| Keep the optional `GOW3_GCN=1` GCN-to-MSL path diagnostic-only. | A bounded run translated its latest 512 draw events but produced black output with a large yellow polygon; three actual fragment shader pairs still fall back on multisampled textures. The translator's Metal texture path accepts only Color2D and does not reproduce full GPU resource/cache semantics. | Tested; not promoted |
| Validate captured shaders with the pinned renderer's SPIR-V profile and exact capture inputs. | The probe consumes captured flat-user-data reads and their guest memory values, preserves resolved-resource provenance, emits SPIR-V 1.6, runs `spirv-val --target-env vulkan1.3`, and compiles cross-compiled MSL to Metal AIR. The latest VS/PS and all three guest VS buffers pass. This is frontend evidence only, not Vulkan pipeline or game output evidence. | Implemented; one captured shader pair passes |
| Validate DCB, index, vertex descriptors, and shader dependencies before blaming vertex fetch. | The bounded capture now saves the pinned translator's five resolved V# inputs and three complete VS guest buffers, with manifest hashes. The diagnostic Metal replay binds those exact resources, the captured index stream, viewport/scissor and decoded base vertex. Two runs have identical readbacks, but render only 158 pixels with no known-good reference; guest depth, blend, textures and the rest of the pass are absent. | Implemented for one complete-input diagnostic draw; full render-pass replay pending |
| Test KosmicKrisp first and MoltenVK independently. | Driver selection uses required semantics and representative workloads. KosmicKrisp remains unavailable because the SDK installer crashes before component selection. MoltenVK 1.4.2 is measured: diagnostic workloads pass, but required `robustBufferAccess2` and `nullDescriptor` are missing. | MoltenVK PARTIAL; KosmicKrisp NOT TESTED |
| Keep the imported GPU build and patches isolated until runtime contracts and Vulkan compatibility are real. | Candidate commit `2ea5d5c` adds a tested v1 guest-memory callback boundary; the dylib still depends on 9 non-memory runtime symbols/globals absent from the primary runtime. The probe's diagnostic device is not renderer-compatible. | Active |
| Do not route guest submissions through the imported resolver until address and ABI adapters are explicit. | The runtime stores guest VA as offsets under an arbitrary `mem_base`; the candidate now treats guest addresses as numeric VAs and routes audited accesses through its v1 callback API. The app's static import shims take `GuestContext*`, while `gow3gpu_resolve` returns PS4_SYSV function addresses and has no current runtime call site. | Active |
| Keep guest memory access explicit and short-lived through checked leases. | The primary runtime validates full ranges, permissions, extent coverage and pointer arithmetic. Leases hold the direct-memory lock before the VM extent lock; unmap holds the direct-memory lock through alias detachment and extent release. The isolated candidate's v1 callback adapter adds sparse reads, write-back, reverse host mapping, acquire/release PM4 synchronization, protection, and invalidation hooks; a synthetic native arm64 test passes. The primary runtime has not installed the callbacks or connected page-fault ownership. | Implemented; primary adapter pending |
| Dispatch imported GPU page faults before generic fatal signal reporting. | The runtime now atomically loads an optional handler and offers SIGSEGV/SIGBUS to it before dumping a crash. A synthetic callback test verifies handled/unhandled dispatch and callback removal. macOS uses 16 KiB host pages while the candidate tracks 4 KiB guest pages, and the candidate handler is not installed; this does not enable page protection yet. | Dispatch seam tested; tracker integration pending |
| Keep video decoding in the existing ARM64 HLE and copy guest buffers through checked memory APIs. | The captured game reaches `sceVideodecCreateDecoder`, Reset and Decode after the resource query. The HLE now uses the already-installed ARM64 FFmpeg libraries for H.264 and converts output to NV12; one synthetic access unit and one real game frame pass through. This adds Homebrew FFmpeg runtime libraries to `ps4_app`; decoded-to-presented cinematic correctness remains open. | Implemented; game frame decode observed, presentation unverified |
| Use the smallest local macOS Vulkan portability fix. | The unpatched source cannot create a MoltenVK instance because it omits portability enumeration and device subset enablement. The isolated patch only adds those loader/device requirements; it does not remove required renderer features. | Committed with the native port at isolated branch `342f841`; build passed |
| Keep local game inputs and captures out of version control. | The user supplied paths contain proprietary assets and derived guest code. | Active; enforced by `.gitignore` |

## Ownership target

| Subsystem | Owner after integration |
|---|---|
| Recompiled CPU, HLE, guest address-space mapping | Existing ARM64 runtime |
| GNM imports, PM4, shader compilation, texture/image cache, render state | Imported GoW3/shadPS4 GPU |
| GPU completion and interrupts | One explicit bridge contract with the existing equeue/thread runtime |
| Page tracking | Shared guest-memory API; runtime owns mappings, GPU cache subscribes to invalidations |
| Presentation | Integrated VideoOut path with one renderer owning each presented frame |
| Custom Metal renderer | Diagnostic/differential backend only |

Each shared contract still needs concrete API and synchronization tests before integration.
