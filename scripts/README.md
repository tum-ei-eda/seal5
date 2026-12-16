# Demo monitoring (optional PoC)

Console output defaults to automatic terminal detection: rich on a TTY, compact
when redirected (including CI). For concise resource
heartbeats and progress from quiet LLVM builds:

```sh
python3 scripts/monitor_demo.py \
  --display compact --interval 10 \
  --build-progress --progress-interval 5 \
  --output /tmp/seal5-demo-diagnostics.jsonl \
  -- env VERBOSE=0 PROGRESS=1 DEST=/tmp/seal5_llvm \
  venv/bin/python examples/corev_demo.py
```

Example console records (illustrative values):

```text
[seal5.runner] 14:02:10 | host CPU 87.5% (peak 94.2%) | load1 7.30 (peak 7.40) | RAM 8.20/15.60 GiB (peak 8.40)
[seal5.runner] 14:02:15 | LLVM building | all | 435/1200 steps (36.2%)
```

CPU utilization is host-wide, normalized to 0–100% across all CPUs. Load is the
host's one-minute load average. RAM usage is total minus available memory.
Peaks are the highest observed samples during this invocation, not OS lifetime
peaks or exact process-tree peaks. These host values can include unrelated work
and differ from container limits; the JSONL still includes the full cgroup,
memory, disk, process and pressure diagnostics. Short-lived peaks between
samples can be missed.

Build progress uses an opt-in `SEAL5_BUILD_PROGRESS_FILE` side channel from
Seal5's LLVM build helper; stdout/stderr remain connected normally. The monitor
creates and removes its own temporary file. Default Ninja `[finished/total]`
output provides completed steps and percentage; CMake Makefiles `[percent%]`
provides percentage only. Progress resets for each build invocation. A percentage
measures build steps, **not elapsed or remaining time**. No-work builds and custom
status formats may show no counters. Configuring CMake is not reported as build
progress, and progress does not cover builds that bypass Seal5's LLVM helper.

The monitor polls separately from resource sampling and prints only changed
build status. Very short build invocations may finish between polls. The existing
exit-status preservation and process-group signal forwarding remain active.
Neither new option is enabled in CI by this PoC.

The manual demo workflow enables compact output and build progress with both
intervals set to 60 seconds, including its optional cached rerun. During a
two-hour build this adds at most about 240 periodic monitor lines, plus lifecycle
records. Child-process output is unaffected. A fixed-width ASCII progress bar
keeps archived CI logs readable without terminal redraws or ANSI colors.

Use `--display rich` to force resource bars and `--display compact` to opt out.
`--display json` restores the original console JSON. Colors follow terminal
capabilities and `NO_COLOR`; override with `--color always` or `--color never`.
Rich output colors resource lines cyan, status lines green and failures red.
It uses complete lines rather than cursor redraws so child build logs can remain
connected without corrupting a live dashboard. JSONL files never contain styling.
