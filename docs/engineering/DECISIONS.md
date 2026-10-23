# Engineering decisions

Updated: 2026-10-23.

| Decision | Rationale | Status |
|---|---|---|
| Preserve the existing native ARM64 CPU/runtime. | The current binary runs natively on Apple Silicon and reaches the opening sequence. | Active |
| Make the GoW3-adapted shadPS4 video core the target production GPU owner. | Exact candidate commit `b907d8a9f2324ba5f514fbfe7de803e027c6ca26`, shadPS4 base `b4e7ae776071ceb1dd35004577a8719481e1d258`; three required game-specific regressions pass, and full standalone CMake target now builds arm64 in an isolated worktree. | Approved; standalone build passed; runtime integration pending |
| Keep custom Metal as a diagnostic comparison backend. | Its current PM4 and texture path produces corrupted geometry and textures; it is not a correctness oracle. | Active |
| Do not route through the existing `gow3gpu_bridge.cpp` as-is. | It is a placeholder with fabricated NIDs, no runtime callers, an in-memory map that does not own guest memory, and forwarding back to Metal. | Active |
| Keep the vendored shadPS4 shader recompiler separate from the full GPU backend. | Its GCN-to-SPIR-V frontend can be useful, but its current MSL integration cannot replace the Vulkan GPU resource and synchronization layers. | Active |
| Validate captured shaders with the pinned renderer's SPIR-V profile and exact capture inputs. | The first probe used stale hard-coded guest addresses/user-data and SPIR-V 1.0. It now validates manifest sizes/hashes, uses values from the captured draw, emits SPIR-V 1.6, runs `spirv-val --target-env vulkan1.3`, then compiles cross-compiled MSL to Metal AIR. This is frontend evidence only, not Vulkan pipeline or game output evidence. | Implemented; one captured shader pair passes |
| Validate DCB, index, vertex descriptors, and shader dependencies before blaming vertex fetch. | The bounded capture proves selected `DRAW_INDEX_2` state, base-vertex register state, exact `AmdGpu::Buffer` decoding, index bounds, finite float3 inputs, and complete direct VS buffer dependencies. A diagnostic Metal replay now executes the pinned translated VS/PS and has identical repeated readbacks; its tiny output has no reference and is not accepted as correct game geometry. | Implemented for one diagnostic draw; full render-state replay pending |
| Test KosmicKrisp first and MoltenVK independently. | Driver selection uses required semantics and representative workloads. KosmicKrisp remains unavailable because the SDK installer crashes before component selection. MoltenVK 1.4.2 is measured: diagnostic workloads pass, but required `robustBufferAccess2` and `nullDescriptor` are missing. | MoltenVK PARTIAL; KosmicKrisp NOT TESTED |
| Keep the imported GPU build and patches isolated until runtime contracts and Vulkan compatibility are real. | The dylib exports its C API but depends on 14 runtime callback/global symbols absent from the primary runtime. The probe's diagnostic device is not renderer-compatible. | Active |
| Do not route guest submissions through the imported resolver until address and ABI adapters are explicit. | The runtime stores guest VA as offsets under an arbitrary `mem_base`; the GPU code directly dereferences VAddr values. The app's static import shims take `GuestContext*`, while `gow3gpu_resolve` returns PS4_SYSV function addresses and has no current runtime call site. | Active |
| Keep guest memory access explicit and short-lived through checked leases. | The primary runtime validates full ranges, permissions, extent coverage and pointer arithmetic. Leases hold the direct-memory lock before the VM extent lock; unmap holds the direct-memory lock through alias detachment and extent release. Synthetic tests cover aliases and permission failures. This is a boundary primitive, not a completed GPU bridge: existing raw accesses and imported `VAddr` dereferences remain. | Implemented; imported-GPU adoption pending |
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
