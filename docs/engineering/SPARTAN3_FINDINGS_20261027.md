# Operation Spartan: "Breaking the 45 FPS Ceiling" — checked against the code, with measurements (2026-10-27)

Branch `sol/spartan-profile-attribution`, on top of `f18b6db`. This note is my own account of what the third
forensic report claimed, what the code says, what I changed, what I measured and what I found that the report
does not mention. A second session reviewed the same report in this tree at the same time; its table-by-table
review is [`OPERATION_SPARTAN_REVIEW_20261027.md`](OPERATION_SPARTAN_REVIEW_20261027.md). I did not repeat it; this
note adds what I verified myself and the measurements that review could not make.

## 1. Summary

- **The report's diagnosis is plausible but its budget was wrong.** It sized the gap at 7.7 to 9.7 ms from the
  38 to 41 FPS A/B means. Those means mix flips of 500 to 5,000 draws. In the real heavy scene (2,500+ draws per
  flip) this machine runs at **21 to 26 FPS (38 to 47 ms mean frame)**; 60 FPS needs about **21 ms** off, not 8 ms.
- **The first heavy-scene measurements now exist** (this was the report's P0 gate): a pass census of render
  attachments, the pass-end table, per-frame specialisation costs and a sampler A/B, all in a 2,500-draw scene.
  Section 4.
- **Attachment stores:** about **72% of colour and 63% of depth store pixels end in an immediate reload** by the
  next pass, so they are needed. **0% of colour stores** are cleared unread. About **27% of depth store pixels**
  are cleared by the next pass with no observed read: the one measured dead-store candidate.
- **Nothing in the report's CPU list can supply 21 ms.** The sampler cache I added saves **0.15 ms per frame** of
  draw-thread CPU (measured). Wave64 lowering never ran in any shader of the heavy sessions.
- **A crash the report does not mention:** the draw-recording thread crashes at the cut that ends the ~4 s
  727-draw Hades scene, in 2 of 9 harness transitions (the old runtime too). The process then hangs with no
  picture, and the audio device drains to silence. That is what "the audio gets cut off at the scene" looks like
  from outside. Section 5.

## 2. What the report got wrong or left unmeasured

| Report statement | What I found |
|---|---|
| Heavy scene is 38 to 41 FPS, 7.7 to 9.7 ms from 60 | 2,485 to 2,660 draws per flip: mean 38.0 ms (26.3 FPS) in the cleanest run, 40.9 to 46.6 ms in the others; median 33.3 ms, p95 66.7 to 83.3 ms. 60 FPS needs 21 ms off. The machine was not idle (load 4 to 7). |
| No current heavy-scene data exists | It does now, but only from a long route: see section 6. The harness caps a run at 300 s unless `GOW3_LAB_MAX_SECONDS` is raised; the heavy scene starts about 295 s in. |
| "Hundreds of encoders per game frame" is obsolete | Not re-measured here. The pass-end table shows 8,000 to 20,000 pass ends per 10 s in the heavy scene. |
| GOW3_NO_MSAA is a ready A/B | Absent from this tree (also noted by the other review). |
| Upstream wave64 commit `2f40f87b` may help | It is a correctness change (lowers MBCNT with its ballot), not a speed change. No compute shader in these sessions triggered the lowering at all. Not backported. |

## 3. Claims checked in the code

All verified in the current tree unless marked.

| Claim | Where | Result |
|---|---|---|
| Every attachment is stored; load is clear-or-load | `vk_scheduler.cpp` `BeginRendering` | True. |
| Dirty texture upload ends the render pass | `texture_cache.cpp` `RefreshImage` | True (pass-end table: `texture_cache.cpp:1291`, 137 ends per 5 s, 12 resumed). |
| Fragment arithmetic omits `NoContraction` (KosmicKrisp turns it into safe math) | `emit_spirv_floating_point.cpp:10-26`, `GOW3_PRECISE_SHADER_MATH` | True. |
| Graphics compile is async; compute and tessellation are synchronous | `vk_pipeline_cache.cpp:850`, `:1375` | True. |
| Eviction readback calls `scheduler.Finish()` | `texture_cache.cpp` lines 75, 177, 182, 254, 330 | True; no stall attributed to it in these runs. |
| `KK_CMD_POOL_BO_MAX` is already 32 to 1024 | `scripts/lab/patches/kosmickrisp-cmd-bo-pool.patch` | True. |
| `SceneTargets::Forget` runs on image delete | `texture_cache.cpp` `DeleteImage` | True. |
| `GetSampler` hashes and takes a shared mutex per call | `texture_cache.cpp` | True (3,364 calls per frame in the heavy scene). |
| A render-termination census exists | `GOW3_PERF_DIAG=1` prints "Pass end: file:line; count, resumed" | Already there; I used it, did not rebuild it. |
| Upstream `2f40f87b` | Fetched the patch | Correctness change to MBCNT lowering; moves `LowerHardwareIntrinsics` after `LowerWave64BallotPass`. |
| `GOW3_RENDER_RES` is the resolution knob | `vk_temporal_upscaler.cpp:196`, `gow3_settings.cpp:244` | Exists as a startup compatibility path; I did not run a matrix with it (unverified that it changes scene raster work). |

## 4. What I added, and what each measured

All of it is off by default except the sampler cache and the crash-handler change.

| Change | Files | Result |
|---|---|---|
| **Attachment liveness census** (`GOW3_ATTACH_CENSUS=1`): follows each stored attachment to the first thing that touches the image next, every 10 s | new `vk_attachment_census.{h,cpp}`; hooks in `vk_scheduler.cpp`, `vk_rasterizer.cpp`, `image.cpp`, `texture_cache.cpp` | Heavy scene below. The second session later refined the report text. Reads that bypass `Image::GetBarriers`, guest readbacks and aliases are not seen, so "cleared" is a candidate, not proof. |
| **Per-thread sampler cache** in `TextureCache::GetSampler`, keyed by the same 64-bit hash as the shared map, valid for one GC tick and one destroy generation; `GOW3_SAMPLER_TLS=0` turns it off; `GOW3_SPEC_STATS=1` prints the cost | `texture_cache.{h,cpp}`, `gow3_toggles.h`, `driver.cpp` | A/B in the same scene: 0.355 ms per frame without (2,665 calls), 0.210 ms with (98% served per-thread). About 0.15 ms of draw-thread CPU. No FPS effect. |
| **Wave64 lowering census** (`GOW3_WAVE64_CENSUS=1`) | `lower_wave64_pass.cpp` | No line printed in any session: no compute shader needed lowering. |
| **Crash handler for host threads** now prints the faulting PC, LR, FP and registers, and ends with `_exit(1)` instead of `exit(1)` | `runtime/core/recomp_runtime.c` | `exit` ran destructors that waited on the crashed thread: the process hung for 460 s with audio silent. |
| **Video decode timing** (`PS4_VIDEODEC_LOG=1`), from earlier today | `ps4_videodec.c` | Commit `f18b6db`. |

### Heavy-scene numbers

Heavy flips are those with more than 1,500 draws (2,485 to 2,660 per flip).

| Run | Flips | Mean ms | FPS | Median | p95 |
|---|---:|---:|---:|---:|---:|
| plain (no diagnostics) | 532 | 38.0 | 26.3 | 33.3 | 66.7 |
| census + pass-end diag | 471 | 40.9 | 24.4 | 33.3 | 66.7 |
| sampler cache off | 419 | 43.6 | 23.0 | 33.4 | 83.3 |
| sampler cache on | 406 | 46.6 | 21.5 | 33.4 | 83.3 |
| recording check on | 354 | 41.9 | 23.9 | 33.4 | 83.3 |

One run per row, machine busy (`assistant_service` about 90% CPU, WindowServer 45%, Gemini 31%). The spread
between rows is load, not the switches. Frame times are quantised by the 60 Hz vblank.

### Attachment census, heavy scene (two 10 s intervals)

| Attachment | Stores per 10 s | Next touch was a read | Cleared before any read | Next pass loaded it | Destroyed unread |
|---|---:|---:|---:|---:|---:|
| Colour | 16,682 / 15,305 | 26% (px 28%) | 0% | **74% (px 72%)** | 0% |
| Depth | 9,486 / 8,459 | 12% (px 10%) | **24% (px 27%)** | 64% (px 63%) | 0% |

Reading it:
- Three quarters of attachment stores exist because the **next pass binds the same image again**. The
  `GOW3_PERF_DIAG` table says only 2% of pass ends resume the *same* render state, so those next passes differ in
  attachment set or state. The saving there is not a store-op change; it is fewer or larger passes.
- Depth stores cleared by the next pass are a real candidate. A store cannot be dropped at pass end: Vulkan needs
  the store op when the pass begins, so this needs lookahead (defer a pass's begin until its successor is known).
  I did not build that.
- Colour has no cheap win: none are cleared unread.

### Pass-end sites, heavy scene (5 s window)

| Site | Ends | Resumed the same pass |
|---|---:|---:|
| `vk_runtime.cpp:879` (`FlushBarriers`) | 5,776 | 124 |
| `vk_scheduler.cpp:82` (render state changed) | 1,479 | 0 |
| `vk_runtime.cpp:265` | 496 | 0 |
| `vk_runtime.cpp:116` | 142 | 140 |
| `texture_cache.cpp:1291` (`RefreshImage`) | 137 | 12 |
| `vk_object_motion.cpp:126` | 124 | 0 |

`FlushBarriers` ends dominate, as before, and are almost never a split of the same pass.

### Per-frame costs in the heavy scene (with the timers on)

`GetGraphicsPipeline` 12.96 ms (2,287 calls), `GetProgram` 8.91 ms (4,561 calls), specialisation 6.74 ms,
`CollectRingBindings` 4.62 ms (6,283 buffers, 24.8 MB), `GetSampler` 0.27 ms (3,364 calls). These timers nest, run
on worker threads and add their own cost; they are **not comparable** to the 1.82 ms measured earlier in a lighter
scene, and they are not on the GPU critical path. Do not add them.

## 5. New finding: the draw thread crashes at the end of the Hades scene

The user showed the frame (Hades chained to a pillar) and said the audio always cuts off there.

**What happens.** Every harness run passes through the same 727-draw scene, about 4 s (230 to 254 flips at 60
FPS). Then the game cuts to the next scene. In 2 of 9 transitions the draw thread (`DrawPipe::Run`, stage B)
died with `FATAL: Signal 11 ... (no guest context)`:

| Run | GPU library | Crash site |
|---|---|---|
| `census_2` | current build | `DynamicState::CommitWith` inside `Rasterizer::UpdateDynamicState`; fault address `0x20000` |
| `oldlib_1` | installed runtime `20261026-172758` (no changes of today) | `Runtime::FlushBarriers` to `kk_cmd_tramp_CmdPipelineBarrier2` to Apple `AGXG14GFamilyRenderContext barrierAfterEncoderStages`; fault address `0x778` |

So it is **not** caused by the census, the sampler cache or any change of today. Both sites are the draw thread
recording commands for the first draws after the cut. Seven other transitions were clean: `rec_1`, `plain_1`,
`census_3`, `tlsoff_1`, `tlson_1`, and the two decode-log runs (section 5.2).

**Why the audio stops.** After the crash the process did not exit: `exit(1)` hung on a thread that no longer
existed. The frame counter stopped (86 s of flips in a 600 s run), the AJM decoders kept running for about 50 s,
then the mix went to digital silence and stayed there for 460 s. No underrun counter moved. The audio is a
downstream symptom.

**What I did.** The host-thread branch of the fatal handler now prints the PC, LR and registers and exits with
`_exit(1)`. No crash has happened since, so I have no register dump yet.

**Hypothesis, not proven.** Command recording is shared between threads: `Scheduler::CommandBuffer()` switches the
scheduler into direct mode from whichever thread asks, and `direct_mode` is a plain bool. A thread that records
raw (the presenter, the GPU command thread) while the draw thread records deferred or direct commands would
corrupt the chunk (a bad closure pointer, `0x20000`) or the Metal encoder (an ended encoder, `0x778`). Both crash
sites fit. `GOW3_RECORDING_CHECK=1` reported no conflict in the one run I made with it, and did not crash: it may
change the timing.

**Status of the toggle A/B.** I started it (`docs/handoff/bench/ab_cut.sh`, 10 rounds of base, `DrawPipeline`
off, `ThreadedRecording` off) but every run was blocked at start because the external game drive was not mounted.
Nothing was measured; the empty results were discarded and the script now stops at once when the game files are
missing. It still has to be run with the drive connected (about 3 hours).

**Next steps.**
1. Repeat default runs until one crashes with the new handler, to get the PC and registers.
2. A/B with the toggle file (`GOW3_TOGGLE_FILE`): `DrawPipeline` (bit 37 = 137438953472) and `ThreadedRecording`
   (bit 16), 10 transitions each.
3. Compare with this morning's `ps4_app` (`ps4_app.tso_on`) to see whether the video-decode threading
   (`PS4_VIDEODEC_THREADS`) matters.

### 5.2 Decode-log runs

Both crashed runs had `PS4_VIDEODEC_LOG=1` on and the other five did not, which looked like a pattern. I ran the
route twice more to test it: `PS4_VIDEODEC_LOG=1` alone, and with `PS4_VIDEODEC_THREADS=1` (single-threaded
decode). Both passed the cut and reached the heavy scene. So neither the log nor the threaded decode separates
crashed from clean runs. The two crashes are 2 of 9 transitions with no flag in common.

## 6. How to reproduce a heavy scene

```bash
cd docs/handoff/bench
GOW3_LAB_MAX_SECONDS=400 python3 bench_cfg.py NAME 330 320 \
  PS4_GOW3GPU_LIBRARY=/tmp/gow3gpu-arm64-dense-range-build/libgow3gpu.dylib \
  GOW3_ATTACH_CENSUS=1 GOW3_SPEC_STATS=1 GOW3_PERF_DIAG=1
```

Timeline of the route (`PS4_PAD_AUTOPRESS=4000` is added by `bench_cfg.py`): boot 15 s, a movie with audio from
about 20 to 135 s, silence while loading to about 160 s, a second movie 185 to 265 s, loading to about 295 s, then
the 727-draw Hades scene for about 4 s, then the heavy scene (2,200 to 2,600 draws per flip). Without
`GOW3_LAB_MAX_SECONDS` the harness refuses runs over 300 s and ends at the second movie. Stats print to
`stdout.log` (`Frame stats`, `Spec stats`, `Pass end`); the census and crash text go to `stderr.log`.

## 7. Backlog items I did not apply, and why

| Item | Reason |
|---|---|
| Dead-attachment store elimination | Measured candidate only for depth (27%); needs a deferred pass begin so the store op is known. Colour has no dead stores. |
| MSAA classification / resolve-only targets | Needs a later-use census per MSAA target; `GOW3_NO_MSAA` does not exist and a one-sample substitute broke rendering before. |
| Hoist texture uploads before the pass | Needs a proof no producer draw sits between; 137 pass ends per 5 s from `RefreshImage` is small next to 5,776 from barriers. |
| Batch `copy_image` / tessellation reuse | No heavy-scene encoder or tessellation timing yet; no complete dependency key. |
| Selective precision, hot-fragment MSL review | Needs hot shader identity from a per-pass GPU timing run; not captured. |
| 1080p/900p/720p matrix, Metal counters, MSAA A/B | Route to the heavy scene now exists; not run. `GOW3_RENDER_RES` effect on scene raster work unverified. |
| Wave64 upstream backport | Census found no lowering in any shader. |
| Async eviction readback, SceneTargets stress, compute/tess recipes | No transition stall attributed to them in these runs. |
| Submit coalescing, MoltenVK, bigger BO pool | The report itself rules these out. |
| Cutscene timestamp chain | The cutoff has a cause (section 5); the chain is only needed if audio still drifts after the crash is fixed. |

## 8. Order of work from here

1. Fix the Hades-cut crash (section 5): it ends the user's session.
2. Run the heavy-scene resolution matrix and a Metal per-pass timing capture with the diagnostic driver, now that
   the route exists. Close the browser, Gemini and anything else first: the machine was not idle.
3. Decide on pass lookahead (depth stores, merging passes that differ only in attachment set) from those timings.
