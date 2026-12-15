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
