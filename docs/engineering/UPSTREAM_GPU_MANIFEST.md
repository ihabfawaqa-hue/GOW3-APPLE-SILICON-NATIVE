# Upstream GPU manifest

Updated: 2026-10-23. Full source and platform work are isolated at `/Users/ihabfawaqa/Downloads/gow3-arm64-gpu-import`, branch `luna/gow3gpu-integration`. This primary repository does not link that library into `ps4_app`.

## Provenance and required fixes

| Item | Value |
|---|---|
| Candidate | `https://github.com/Sohebdsa/gow3_pc`, branch `gow3`, repository commit `b907d8a9f2324ba5f514fbfe7de803e027c6ca26` |
| shadPS4 base | `b4e7ae776071ceb1dd35004577a8719481e1d258` from candidate `gpu/VENDOR.txt` |
| License | GPL-2.0-or-later GPU source; per-file notices and third-party licenses retained |
| Target tested | macOS 27.0, Apple M2, native arm64 |

The candidate includes all three requested GoW3 fixes and their regression tests; all tests pass on native arm64:

| Commit | Behavior | Test |
|---|---|---|
| `036d5d7d78f5fef7b88ffa69b4f07bee108f697f` | Image alias synchronization | `test_aliasing.cpp`: PASS |
| `4676e1c47171f1b1f255d70de3a5f8f07479770f` | Effective depth/stencil state | `test_depth_stencil_state.cpp`: PASS |
| `9c88add1e69657c87f215628573633a0529fa9a9` | Scaled MIN/MAX blend rewrite | `test_blend_rewrite.cpp`: PASS |

## Current isolated build/import record

The isolated candidate target compiles and links as `/tmp/gow3_gpu_import_cmake/libgow3gpu.dylib` (Mach-O arm64). The source import is `d003e97`; the native port, feature probes, local platform/ARM64 adaptations, and exact submodule gitlinks are committed on isolated branch `luna/gow3gpu-integration` at `342f841`. Candidate commit `2ea5d5c` adds the versioned guest-memory API, checked guest-address reads/write-backs and PM4 atomic access, plus its synthetic arm64 test. The VMA license/hash, Homebrew build dependencies, and full patch record are listed in the import worktree's `third_party/gow3gpu/IMPORT_MANIFEST.md`.

The local changes add native timing/thread helpers, ARM-safe CPU relax, Mach-O embedded-font symbols, PM4 address conversion, macOS build rules, and Vulkan portability-enumeration/device-subset setup. They do not remove the renderer's required device features or alter Liverpool/shader/cache/render algorithms. The C ABI registration smoke resolves a known kernel NID using test-only runtime callback stubs; it is not a guest-memory or GPU-initialization test.

The dylib now has 9 unresolved non-memory `runtime_*` callbacks/globals not implemented/exported by the primary runtime: disabled-optimization state, errno, fault recovery, file translation, timing, restart, host-thread attachment, and TSC frequency. Its versioned memory API has passed an isolated contract test, and the audited texture, buffer, rasterizer, shader, sampler and Liverpool guest-address paths now use numeric guest VAs through that service instead of direct host-pointer casts. The primary runtime has not installed the callbacks or connected its page-fault and GPU-write invalidation ownership, so this is not a live integration.

The import ABI also differs. The primary app resolves guest imports to generated `shim_*(GuestContext*)` wrappers; `sceGnmSubmitCommandBuffers` is decoded there and currently calls the Metal processor. The imported `gow3gpu_resolve(const char *scoped_nid)` returns PS4_SYSV function addresses, and the primary runtime has no call site or adapter for that resolver. These pointers must not be cast to `GuestContext*` shims. The candidate init path constructs a Vulkan presenter, the ABI has no shutdown function, and window closure calls `_Exit(0)`. Therefore this compiled standalone library is not integrated into production.

## Vulkan evidence

MoltenVK 1.4.2 on Apple M2 (Vulkan API 1.3.357, driver version 0.2.2210) advertises the source's required extensions. Core `robustBufferAccess=true`, but the source-required `robustBufferAccess2=false` and `nullDescriptor=false`, while `robustImageAccess2` and divisor support are available. The candidate explicitly asserts and enables all three robustness2 features and creates null resource descriptors in rasterizer paths. Strict device creation returns `VK_ERROR_FEATURE_NOT_PRESENT`; core robustness is not treated as an equivalent feature substitute. The [Khronos Vulkan specification](https://registry.khronos.org/vulkan/specs/latest-extensions/man/html/VkPhysicalDeviceRobustness2FeaturesEXT.html) defines `nullDescriptor` separately as null resources acting as unbound descriptors.

A separate diagnostic device filtered to supported bits passes the measured swapchain present, push-descriptor compute/storage-image readback, offscreen readback, shared-image-allocation alias, and UNORM/sRGB view tests. D16S8 and D24S8 are unsupported; D32S8 is supported. The pinned `GetSupportedFormat` path can fall back from D16S8 to D32S8, but guest depth upload/sampling/stencil/readback semantics have not been validated. The aggregate renderer verdict is PARTIAL, not PASS. The unpatched source instance path separately fails with `VK_ERROR_INCOMPATIBLE_DRIVER`; the local Apple portability patch allows M2 enumeration but does not fix required feature support.

KosmicKrisp remains NOT TESTED. The official SDK installer crashed before component selection; its licensing flow was not bypassed. The probe sources and exact interpretation are under the isolated `scripts/lab/probes/vulkan/` directory.

## Integration boundary still open

The production app remains on custom Metal. The primary runtime now exposes GPU-specific checked memory access and a tested first-priority SIGSEGV/SIGBUS dispatch slot, but no imported handler or v1 guest-memory callbacks are installed. Safe integration still needs a host page-protection overlay (the Mac uses 16 KiB host pages while the candidate tracks 4 KiB pages), a `GuestContext`-to-PS4_SYSV import adapter, the 9 remaining host callbacks, GPU write invalidation, EOP/equeue synchronization, and ordered init/shutdown. Do not link test stubs or promote the diagnostic Vulkan device as a renderer.
