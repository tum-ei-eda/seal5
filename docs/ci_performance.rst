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

The compiler cache remains capped at 512 MiB per configuration with stable keys
and no timestamp suffix. This avoids accumulating snapshots across the weekly
matrix under the shared repository cache budget. Exact cache hits do not refresh
the saved entry: a larger or rotating cache needs a separate bounded retention
policy. This cache does not eliminate linking or LLVM TableGen work. Compare
cache misses and stage times on repeated runs with the same configuration.

``MINIMAL_INTERMEDIATE=1`` (or ``minimal_intermediate=True`` in the wrapper)
is experimental and is deliberately not enabled in CI. It requests only
``pattern-gen,llc,opt`` after PHASE_2, then retains the final build. ``opt`` is
needed to prepare generated code-generation tests. LLVM 23 target-building and
pattern-generation replay provide a dependency smoke check, not a clean
end-to-end benchmark or a guarantee for every demo/LLVM version.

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
