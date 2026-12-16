Demo CI resource settings
=========================

The manual and weekly demo workflows use these settings:

* ``SEAL5_NUM_THREADS=1`` keeps model passes sequential.
* ``SEAL5_PATTERN_THREADS=auto`` limits the instruction worker pool to the
  process CPU affinity (CPU count on platforms without affinity support).
  CORE-V enables this pool with ``behav_to_pat.parallel: true``. Other
  configurations must enable their pattern pool explicitly.
* ``TEST_THREADS=auto`` passes the available CPU count to the single lit
  invocation. The wrapper also accepts ``test_threads=N``.
* ``INSTALL_STRIP=1`` strips installed binaries through the install API.
* ``REDUCED=1`` selects the existing tool subset for builds and installation.
  It retains Clang resource headers and llvm-ranlib; lit's count/not utilities
  are built but not installed. Use a fresh installation destination when
  comparing size: reduced installation does not remove older installed files.

For a cold manual run, check ``cold_build`` in Usage Demo (Manual).
It defaults to false. When enabled, the ccache/sccache action is skipped
entirely, so neither its restore nor its post-job save runs. Existing cache
keys and entries remain untouched. The demo inherits ``CCACHE=0`` and
``BUILD_CACHE=0``; the optional build-cache rerun is also skipped, even if the
separate ``build_cache`` input is set to 1. Weekly runs are unchanged.
The selected cold-build policy is recorded in the job log and CI summary.

The manual workflow uses compact monitor output with resource and LLVM build
polling intervals of 60 seconds. It also enables ``--stage-progress`` and
``--disk-path /tmp``. Stage/pass transitions are event-driven (including short
passes between polls); disk usage and filesystem-wide growth are sampled with
resources. The diagnostics JSONL can later be inspected with ``--follow``.
Live terminal redraws are intentionally not used in archived CI logs.

The compiler cache remains capped at 512 MiB per configuration. Manual and weekly
workflows restore the newest snapshot, falling back to the original stable key
on the first refreshed run. After a successful or failed demo, a populated cache
with new successful sccache writes is uploaded under a run-specific key. This
preserves useful partial compilation work for reruns. Cancelled jobs and jobs
whose cache setup failed skip refresh; cold runs skip it entirely. GitHub API
confirmation of that upload is required before older snapshots (including the
original stable key) are deleted. Cleanup matches the exact configuration family,
Git ref and cache format, preserving unrelated and newer entries. Statistics or
upload failures leave the previous snapshot intact; cleanup failures may leave an
extra snapshot until the next successful refresh. Cache maintenance is nonfatal.

Jobs sharing a configuration and Git ref use the same concurrency group across
manual and weekly workflows, with cancellation of running jobs disabled. Cold
manual runs use separate groups and skip setup, save and cleanup entirely.
The target retention is one snapshot per configuration/ref/format, with temporary
two-snapshot overlap during replacement. Multiple matrix jobs can overlap at once;
512 MiB per configuration is not a repository-wide quota guarantee. The weekly
matrix currently has 16 configurations (up to 8 GiB before manual-only caches and
replacement overlap). No global eviction of unrelated caches is performed.

Hit rate is diagnostic, not the refresh criterion: new successful cache writes
indicate that there is useful new cache content even when the restored cache's
hit rate has not improved. The sccache setup action resets job statistics before
compilation, so the refresh decision covers the current job.

The wrapper defaults to ``DEFER_BUILD=1`` (Python ``defer_build=True``;
CLI ``--defer-build``). It applies PHASE_1/2 before the first compilation,
builds only ``pattern-gen,llc,opt`` for pattern extraction, then builds the
final tool set after applying patterns. This avoids compiling Clang before
changing its builtin headers. With ``SKIP_PATTERNS=1``, only the final build
runs. CMake configuration runs at the first build if no CMake cache exists.
Existing build trees still update the extraction tools before generating patterns.

Use ``DEFER_BUILD=0``, Python ``defer_build=False``, or CLI
``--no-defer-build`` to restore the previous sequence. In that mode,
``MINIMAL_INTERMEDIATE=1`` still narrows the build after PHASE_2 to
``pattern-gen,llc,opt``; it does not remove the initial build.
Custom passes that need compiled LLVM tools before PHASE_2 should use the
previous sequence. Deferred compilation does not change standalone CLI stage commands.

Stage reports retain separate invocation identifiers when grouping pass times.
Two generation invocations separated by an LLVM rebuild are two Gantt bars;
the rebuild is not included in the generation duration.

Reduced installation and stripping are independent. Reduced mode selects fewer
components; stripping removes symbols from installed binaries. The wrapper exposes the merged ``install(strip=True)`` API through
``INSTALL_STRIP`` or ``install_strip=True``; it leaves build-tree binaries intact.

LLVM-IR generation and GMIR conversion also use ``SEAL5_PATTERN_THREADS``
(default: 1 when unset). Split CoreDSL export uses ``SEAL5_CDSL_THREADS``
(default: 1); the single worker avoids Python thread overhead after eliminating
whole-set copies per instruction. These stages run sequentially,
with a bounded worker pool inside each stage. The CoreDSL and LLVM-IR writer
CLIs accept ``--parallel N`` or ``--parallel auto``. CoreDSL workers copy only
one instruction and its set state, with private visitors and writers; metrics
are collected in input order by the parent thread. Python rendering may remain
limited by the GIL; LLVM-IR and GMIR workers run external compiler processes.

Failure diagnostics
-------------------

Manual and weekly demos collect metadata and upload available reports even when
an earlier step fails. Recovery uses ``seal5 report --keep-going`` so one report
writer failure does not suppress the remaining reports. The original job failure
is preserved, and the summary labels recovered results as partial diagnostics.
Metadata archives omit build, install, dependency, cache and temporary extraction
directories. On success, the existing export is reused rather than duplicated.

FileCheck, count and not are built for lit but are not installed in reduced mode.
LLVM configurations without ``LLVM_INSTALL_UTILS`` do not provide FileCheck
installation targets, including the stripped variant.

Compiler cache diagnostics
--------------------------

Manual demos sample sccache hits, misses, hit rate and size every 60 seconds.
Counts are relative to the monitor's initial sample, without resetting shared
statistics. Cold builds disable these queries entirely. Local monitoring supports
both ccache and sccache via ``--cache-stats``; shared activity may contribute to
these counters, and query failures do not fail the demo.
