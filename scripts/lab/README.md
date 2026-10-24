# Local GOW3 test laboratory

The implemented mode is a bounded startup smoke run:

```sh
python3 scripts/lab/iterate.py --mode smoke
```

It builds with Ninja, verifies the executable is ARM64, checks the mounted asset directory, launches only through `Launch_GOW3.command`, records internal framebuffer and GPU draw snapshots, and writes a JSON verdict. Screenshots and proprietary captures go to `~/Library/Application Support/GOW3Lab/runs/` by default. Set `GOW3_LAB_RUNS` to use another local artifact directory. Each completed runtime run contains the original `stdout.log` and `stderr.log` plus a combined `runtime.log` with explicit stream boundaries.

Use `--build-only` to verify the build and architecture without launching the game. Runtime duration is limited to 300 seconds; log, capture, and process RSS limits are enforced. Thermal and memory-pressure samples are recorded when macOS provides them.

To stop an active run, press **Control-C** in its terminal. The runner sends SIGTERM to the process group it started, waits five seconds, then uses SIGKILL on that same group if needed. If the terminal is still open but Control-C is unavailable, send SIGINT to the printed `RUNNER_PID`. The runner will not terminate an already-running `ps4_app` it did not start.

Only `smoke` is advertised. Transition, replay, menu, and gameplay modes are not implemented yet. Frame classes such as `LOW_VARIANCE_FRAME_UNVERIFIED` report pixel statistics only; a captured frame or GPU counter does not prove correct game rendering. Visual authenticity remains unverified until a recognized frame is compared with a reliable reference.

Run `python3 scripts/lab/tests/test_frame_assessment.py` to check that sparse dark title cards are not classified as empty frames while uniform black captures still are.

Run `python3 scripts/lab/tests/test_gpu_sync_log.py` to check that the report records only explicit EOP completion/rejection samples and never infers synchronization from draw counts. The run report's `gpu_synchronization` object is limited to the current backend's sampled log evidence.

Shader-resolved fragment image snapshots are disabled during ordinary smoke runs. For a focused diagnostic, set `GOW3_CAPTURE_FRAGMENT_IMAGES=1` together with `GOW3_CAPTURE_DRAW_VS=0x...` and `GOW3_CAPTURE_DRAW_PS=0x...` before `iterate.py`. Each selected draw records resolved descriptor words and provenance plus at most 8 MiB of mapped guest image bytes; at most eight capture updates are kept. These local captures can contain proprietary game data and must stay outside Git and public artifact systems.
