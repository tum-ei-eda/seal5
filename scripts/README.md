# Demo monitoring

## Live terminal dashboard

Use `--display live` to update the dashboard in place. The LLVM panel shows
the current target, state, steps, percentage, elapsed time, throughput
and estimated time remaining. The host panel shows CPU,
RAM, one-minute load and observed peaks. Each panel has its own UTC sample
time. Only the live terminal view needs the optional Rich package.

```sh
python3 -m pip install rich
mkdir -p build
python3 scripts/monitor_demo.py \
  --display live --interval 10 --stage-progress --build-progress --progress-interval 2 \
  --output build/demo-diagnostics.jsonl \
  -- env VERBOSE=0 PROGRESS=0 LLVM_REF=llvmorg-22.1.8 \
  venv/bin/python examples/corev_demo.py
```

In live mode the monitor pipes child stdout and terminal stderr through
Rich so messages scroll above the panels. Programs that detect a pipe
may buffer output. Redirected stderr keeps its original destination.
Redirecting monitor stdout or using a dumb terminal selects compact lines.

To open a dashboard alongside an existing monitor, point the viewer at
the JSONL file written by `--output`.

```sh
python3 scripts/monitor_demo.py --follow build/demo-diagnostics.jsonl
```

The viewer starts with the latest samples from the most recent run. It
exits with the recorded child status when the run ends. Ctrl+C closes the
viewer without signalling the monitored command.

## Optional Seal5 stages and passes

Pass `--stage-progress` when launching a demo to add a **Seal5 flow** panel.
It shows the current stage and whether it is running, finished or failed.
During patching it includes the phase and patch name. During a build it
includes the LLVM target. During transformation and generation it lists
the active passes, including nested passes working on different models.

```text
Seal5 flow
generate  running
Pass  pattern_gen
Pass  behav_to_llvmir (XCoreVAlu)
Pass  llvmir_to_gmir (XCoreVSimd)
```

Stage reporting works independently of `--build-progress` and the demo's
console log level. The monitor supplies a temporary
`SEAL5_STAGE_PROGRESS_FILE` to the child. Seal5 sends stage and pass
transitions through this file, including short passes between polls.
The monitor records them as `stage-progress` events in the diagnostics
JSONL. A `--follow` viewer displays the latest recorded stage automatically.
Without `--stage-progress`, new runs skip this tracking.

## Optional storage monitoring

Pass `--disk-path DIR` once for each directory of interest. Without these
options the monitor skips filesystem sampling and omits the storage panel.

```sh
mkdir -p build/llvm build/install
python3 scripts/monitor_demo.py --display live --build-progress \
  --disk-path build/llvm --disk-path build/install --disk-path /tmp \
  --output build/demo-diagnostics.jsonl \
  -- env DEST="$PWD/build/llvm" INSTALL_DIR="$PWD/build/install" \
  LLVM_REF=llvmorg-22.1.8 venv/bin/python examples/corev_demo.py
```

The monitor groups directories by filesystem device ID. Each filesystem
gets one bar labelled with the first directory. A suffix such as `+2`
counts additional directories on the same filesystem. The JSONL `disks`
list retains all paths, total, used, free and available bytes, and inode
counts. Available space excludes reserved blocks. The bar uses the same
denominator as `df`, used plus available space.

`Δ used` measures the change in used bytes across the entire filesystem,
including unrelated activity. Positive values mean space was consumed
and negative values mean space was released. The baseline is sampled
before the command starts. Missing or inaccessible directories show as
unavailable and are retried on each resource poll. Their baseline starts
at the first successful sample.

`--follow` displays recorded storage samples with their original baseline.
To monitor local paths while following an existing run, pass `--disk-path`
to the viewer. This replaces the storage view with local samples starting
when the viewer opens, leaving the JSONL file unchanged.

## Append-only output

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

## Interpreting the metrics

### LLVM timing

With `--build-progress`, the live, compact and rich displays report timing
for **one LLVM build invocation**. A typical timing line looks like this.

```text
Elapsed 00:11:16   ETA ~00:05:42   3.22 steps/s
```

The estimate divides remaining work by the rate observed over the last
150 seconds. Ninja reports steps per second. Percentage-only builds use
percentage points per second. The ETA is a duration in hours, minutes
and seconds. It shows `--:--:--` until there is enough progress to
estimate a rate. Timing updates with progress samples. Large translation
units and linking can change the rate substantially.

Each build starts a new timer, including repeated invocations of the
same target. Subsequent Seal5 phases, testing and installation are outside
the estimate. JSONL build records include `elapsed_seconds`, `eta_seconds`
and, when available, `steps_per_second` or `percent_per_second`. The
`--follow` viewer can also estimate timing for older logs using recorded
timestamps. In those logs elapsed time starts at the first observed
progress record for the invocation.

### Host and build counters

CPU utilization is host-wide, normalized to 0–100% across all CPUs. Load is the
host's one-minute load average. RAM usage is total minus available memory.
Peaks are the highest observed samples during this invocation, not OS lifetime
peaks or exact process-tree peaks. These host values can include unrelated work
and differ from container limits. The JSONL includes cgroup, memory,
process and pressure diagnostics. Short-lived peaks between
samples can be missed.

Build progress uses an opt-in `SEAL5_BUILD_PROGRESS_FILE` side channel from
Seal5's LLVM build helper. The monitor
creates and removes its own temporary file. Default Ninja `[finished/total]`
output provides completed steps and percentage; CMake Makefiles `[percent%]`
provides percentage only. Progress resets for each build invocation. A percentage
measures build steps, **not elapsed or remaining time**. No-work builds and custom
status formats may show no counters. Configuring CMake is not reported as build
progress, and progress does not cover builds that bypass Seal5's LLVM helper.

The monitor polls separately from resource sampling and prints only changed
build status. Very short build invocations may finish between polls. The existing
exit-status preservation and process-group signal forwarding remain active.

The manual demo workflow enables compact output, build progress, stage/pass
tracking and disk monitoring for `/tmp`, including its optional cached rerun.
Resource and build polling intervals are 60 seconds; stage/pass transitions
are recorded as they occur. During a
two-hour build this adds at most about 240 periodic monitor lines, plus lifecycle
records. Child-process output is unaffected. A fixed-width ASCII progress bar
keeps archived CI logs readable without terminal redraws or ANSI colors.

Use `--display rich` to force resource bars and `--display compact` to opt out.
`--display json` restores the original console JSON. Colors follow terminal
capabilities and `NO_COLOR`. Override with `--color always` or `--color never`.
The append-only `rich` mode colors resource lines cyan, status lines green
and failures red. JSONL files never contain styling.

### Compiler cache monitoring

Add `--cache-stats auto` (prefers sccache), `--cache-stats ccache`, or
`--cache-stats sccache` to monitor compiler-cache hits, misses, hit rate and size.
It is off by default. Counters are sampled before launching the command and at
`--interval` (including a final sample). Compact/rich output and the live dashboard
show deltas from that baseline; JSONL also retains cumulative counters. Follow mode
replays those recorded values without querying a local cache.

The monitor reads `ccache --print-stats` or
`sccache --show-stats --stats-format json`; it never clears statistics or cache
entries. Query failures/timeouts are nonfatal. A detected counter reset starts a
new measurement window and is reported. Resets that overtake the previous counters
between samples cannot be detected for sccache. If the initial probe fails, the
first successful sample establishes the baseline. Hit rate uses hits plus misses,
excluding uncacheable requests. Shared-cache/server activity from other builds may
also be counted. Querying sccache may start its server.

Manual CI enables sccache statistics every 60 seconds; cold builds use
`--cache-stats off` and make no cache queries.
