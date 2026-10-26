# The engine's time step (2026-10-26)

Question: does game speed fall below real time when the frame rate drops under 60? The port's code comments
said the engine "steps a fixed time per frame". **Measured on this build: it does not.** The engine uses a
variable time step that follows real time.

## How it was found

1. The Windows port's 120/240 FPS patch (`shadps4-emu/ps4_cheats` PR 145, `God_of_War_III_Remastered.xml`,
   CUSA01623 v01.02) is described as raising "the engine maximum framerate from 59.94 to 120 FPS so the
   frametime clamp produces a 1/120 second gameplay delta". Its addresses are for another build, but the
   constant is findable: the float 59.94 (`0x426fc28f`) occurs exactly once in `guest_image.bin`, at `0x35dbe4`.
2. The only code that loads it is `fn_0x1f0a60` (at `0x1f0bc0`), which passes it to `fn_0x1efcf0`. That
   function stores it as `max_fps` (`0x3cdc80`), stores `(int)(max_fps + 0.5)` = 60 (`0x1a77f30`) and fills the
   delta-time globals with `1/max_fps`.
3. `fn_0x1ef8c0` is the per-frame timer. From its x86: it reads the TSC clock (`fn_0x2e9e80`), keeps the elapsed
   ticks at `0x1a77f40`, converts them to frames of 1/max_fps, clamps that to **[1, 4] frames**, averages
   the resulting dt over the last 8, 16 or 30 frames (`0x3cdca0`), and writes the time-scaled delta vector
   (`0x3cdcb0`, read by about 80 functions).

## Measurement

`PS4_ENGINE_DT_LOG=1` prints those values every 50 ms (read from guest memory in `sceGnmSubmitDone`). One
300 s gameplay run, 3,967 samples:

| Real frame time | Samples | Real (ms) | Engine dt (ms) | dt / real |
|---|---|---|---|---|
| up to 17 ms | 3,488 | 16.12 | 16.73 | 1.04 (the minimum clamp, 1/59.94) |
| 17 to 25 ms | 230 | 19.74 | 19.74 | 1.00 |
| 25 to 40 ms | 245 | 31.35 | 31.35 | 1.00 |
| 40 to 70 ms | 4 | 50.40 | 50.40 | 1.00 |

## Conclusions

- Below 60 FPS the game advances by the real elapsed time (up to at least 50 ms; the code clamps at 4 frames,
  66.7 ms). There is no slow motion at 30 to 59 FPS, so an adaptive time step is not needed.
- The minimum clamp is 1/59.94 s, so flipping faster than 59.94 FPS makes the game run fast (as the port's
  frame-limit comment says). The vblank clock is 60.000 Hz, 0.1% from that clamp.
- "Audio sounds faster than the picture in scenes" is therefore **not** explained by frame rate. Measured at
  the same time: the recorded audio timeline of every run since this morning matches the old runtime at 1.00x
  over the first 150 s, the output runs at 1.0x real time against a 48 kHz device, and underruns are lower than
  this morning (4 against 26). Still open: ask for the exact scene; cutscene video decode
  (`PS4_VIDEODEC_THREADS=1` restores single-threaded decode) is the one cutscene-related change made today.

The addresses above are those of this build's image; the diagnostic is only meaningful for it.
