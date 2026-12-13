Pattern generation profiles
===========================

Pattern generation uses one invocation by default. To collect complementary
TableGen rules, configure ``passes.overrides.behav_to_pat.generation_profiles``
globally or in a model's pass overrides::

  models:
    XCoreVAlu:
      passes:
        overrides:
          behav_to_pat:
            generation_profiles:
              - name: legalized
                opt_level: 3
                features: [+seal5-minmax32]
              - name: baseline
                opt_level: 3

Each profile has a unique path-safe name, an IR optimization level from 0 to 3
(default 3), and an optional list of signed feature names. Features are appended
to the normal extraction feature list. They do not change instruction predicates,
extension dependencies, or the feature flags in generated compiler tests.
Machine legalization remains enabled; this setting controls IR optimization.
Older PatternGen revisions hardcoded O3 and cannot accurately run O0/O1/O2.

The first successful profile supplies the IR and generated tests. Other profiles
contribute rules. Complete rules are deduplicated conservatively, including
operand mappings and GlobalISel eligibility flags. Declaration or predicate
mismatches are rejected. This is not semantic-equivalence deduplication.
Existing PatternGen canonicalization helpers remain enabled.

Every attempt is retained below ``<instruction>.profiles/<name>/``. The
``<instruction>.profiles.json`` manifest records failures, commands through the
per-profile artifacts, timings, primary profile and rule provenance. Failed
attempts are excluded from the merge. All profiles failing fails the instruction.
CSV and Markdown pattern reports include ``n_generation_profiles`` and
``n_failed_generation_profiles``; successful fallback never hides a failed attempt.

The GlobalISel expansion budget is applied after merging. Existing exclusions
remain intact. Following the existing conservative test policy, an instruction's
GlobalISel fixture is marked unsupported if its primary profile exceeds the budget;
Oversized supplemental rules do not disable the primary profile tests.
SelectionDAG fixtures remain runnable. An instruction can still have other
importable rules, so an unsupported fixture does not establish that every
GlobalISel input fails.

Profiles support TableGen pattern generation and LLVM's imported GlobalISel
matcher. They do not support format generation or the experimental direct
``gisel_table`` emitter; these combinations are rejected explicitly.

The CoreV demo enables optimized legalized/baseline profiles for XCoreVAlu and
XCoreVBitmanip. Other models keep their existing single-profile behavior. It uses
``seal5-minmax32`` and ``seal5-rotate32`` respectively. True O0 extraction can
still fail on unoptimized stack slots, control flow and specialization helpers;
these are reported failures, not prerequisites for the optimized profiles.
