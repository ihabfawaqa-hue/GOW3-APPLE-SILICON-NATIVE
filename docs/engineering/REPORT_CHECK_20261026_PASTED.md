# Check of the pasted forensic report (2026-10-26, second report)

Later benchmark audit: draw count alone does not confirm that a run reached the stated gameplay
scene. The 2026-10-26 A/B's late frame trigger was scheduled after its 250-second runtime ended;
see [the updated A/B notes](AB_ARGON_20261026.md) for the correction.

Every claim was checked against the code. "Applied" means a change was made.

| Claim | Verdict | Evidence |
|---|---|---|
| Heavy frames take 18 to 22 ms | False | 27 to 29 ms measured (597 heavy flips, base run) |
| Guest-main blocked in `WaitGpuIdle` 14 to 22 ms/flip | True | 20.6 to 21.0 ms/flip |
| GPU command thread stalls in `WaitRegMem` on the display-buffer label | True | 199 waits averaging 15.2 ms, `!= 1` on label 5; 4.8 to 6.9 ms/flip overall |
| Early release of the display buffer (Fix 1) | Applied behind `GOW3_IMMEDIATE_BUFFER_RELEASE=1` | `Flip()` must not reset a label a newer flip already owns (it would trip "Out of order flip IRQ"). Heavy-scene effect not yet measured: the alternating runs landed in the light scene |
| `PendingFenceValue` expires fences early with `RecorderFences` (Fix 2) | Not applied | The long waits are the buffer label, not fences; changing fence semantics risks the heap corruption documented earlier |
| Stage specialization costs 6 to 7 ms/frame (Fix 3) | False | `GetGraphicsPipeline` 1.82 ms/frame, specialization 0.88 ms |
| `ObtainBuffer` takes a recursive mutex 4 to 8 times per draw | False | no recursive mutex in `BufferCache`; the only one is in the scheduler |
| Constant buffers are recopied per draw, no dedup (Fix 3b) | True, not applied | `GOW3_SPEC_STATS` now counts copies, bytes and repeats per frame to size the saving first |
| `SeedWorkerCaches` runs after warm-up with empty worker caches (Fix 4) | False | warm-up builds with the main cache; 2.3 ms per pipeline confirms the disk data is used |
| `SavePipelineCache` races the GPU thread (Fix 4) | False | Mesa locks source and destination in a merge; the caches are internally synchronized |
| `current_count` and the mutex share a 128-byte line (Fix 6) | True (offset 72, not 64) | Applied, then reverted: no measured benefit, and it could not be excluded while audio behaviour was in question |
| H.264 double 3.1 MB copy (Fix 8a) | True, not worth it | a 3.1 MB memcpy is 0.064 ms |
| `crop_rect` crash in `PrepareFrame` (Fix 8b) | Not found | `vk_presenter.cpp` has no `crop_rect` |
| 578 TSO sites, near-zero fault rate | True | 578 lines in `tso_crossing_sites.txt`; 3 crossings in a run |
| QoS should be the default (Fix 7) | Not supported | one sample per configuration; stays opt-in |
