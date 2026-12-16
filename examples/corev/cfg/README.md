# CORE-V configuration ownership

Each `XCoreV*.yml` owns all settings specific to that model and instruction set:
extension metadata, backend features, PatternGen profiles, intrinsic declarations,
and RISC-V operation mappings. In particular, `XCoreVSimd.yml` contains dot-product
rules and `XCoreVMem.yml` contains post-increment rules. The previous `dot.yml`
and `post_increment.yml` overlays have been consolidated into those files.

`corev.yml` contains only shared pass settings and compatibility patches.
`aliases.yml`, `filter.yml`, and `riscv.yml` contain cross-extension settings.
The demo loads the set files, shared defaults, then the shared CORE-V settings
and one version overlay (`llvm21.yml`, `llvm22.yml`, or `llvm23.yml`).

LLVM 21–23 share the same model configurations and test inventory. The LLVM 21
PatternGen parity port is pinned by `llvm21.yml`; its compatibility patch adapts
FP vector legalization, RV32D truncation and register-offset assembly to LLVM 21.
The corresponding LLVM 22/23 patches are disabled on LLVM 21 to avoid double
application. LLVM 20 and earlier are outside the scope of this configuration.

The LLVM 21 port has source, TableGen and focused unit validation; a full generated
compiler build and code-generation test run are still required in CI.

Typed settings merge recursively and feature lists append values that are not
already present. Later scalar settings override earlier ones. Arbitrary dictionary
overrides can replace nested values, so this is not an unrestricted deep YAML
merge.

The exported `inputs` directory preserves original YAML snapshots and their
source manifest; `settings.yml` contains the merged configuration. Both are
intentionally retained.

The LLVM 23 overlay applies the generic packed-DAG PatternGen fix after copying
its pinned dependency sources. It preserves register views, scalar immediate
broadcasts and vector comparison masks during canonicalization. This restores
AVG_SCI_B and MAXU_SCI_B SelectionDAG selection without instruction-name rules or
weaker tests. The patch also installs a focused PatternGen/TableGen regression
fixture in LLVM's test tree. It can be removed once the pinned dependency contains
the fix. LLVM 21/22 overlays are unchanged.
