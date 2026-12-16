Source size reporting
=====================

``seal5 --dir LLVM_DIR report`` writes ``loc.md``, ``loc.json`` and per-file
CSV tables alongside the existing reports. Both demo workflows append the
Markdown report to their CI summary and upload the exports with the reports.
No separate CI invocation is necessary.

Original inputs
---------------

Loading configuration captures the original YAML bytes under
``.seal5/inputs/sources/``, alongside the existing CoreDSL input directory.
``source_manifest.json`` records the original absolute path, SHA-256 digest,
relative snapshot path, language and direct/imported role. CoreDSL imports
are captured recursively using the source directory and configured lookup paths.
Repeated loads of the same path and content count once; changed versions of a
file remain distinct. Basename collisions cannot overwrite other sources.
This is provenance, not attribution of newly authored versus reused inputs.
Existing environments must reload their sources to capture original YAML;
reporting never reconstructs originals from merged settings.

Effective configuration
-----------------------

``effective-config/all.yml`` exports the complete current settings. Each
top-level category also has a root-wrapped YAML export. These include defaults,
generated settings and runtime state and must not be added to manual input LOC.
Scalar value occurrences exclude mapping keys and expand aliases logically;
they are insensitive to block versus flow formatting. They measure configuration
size, not semantic complexity or development effort. Category LOC need not sum
to the whole export because serialization can represent aliases differently.

Compiler delta
--------------

The report compares tracked source files in the current LLVM worktree with
``llvm.state.base_commit``. This includes staged and unstaged changes, and
manual/shared patches as well as generated changes. A prepatched base is not a
clean upstream base. Untracked files are excluded. Added, modified and deleted
file counts are separate; files modified is not files newly added.

Recognized source suffixes are ``.td .cpp .h .c .cc .inc .ll .s .py .cmake .txt``.
Files in ``test``, ``tests`` or ``unittests`` directories are reported separately.
LOC excludes blanks and comment-only lines; C-like block comments are handled
using full-file context. Other languages use their full-line comment marker;
Python docstrings count as code. Test nonblank lines are also reported because
lit/FileCheck directives are comments but are meaningful test inputs.

Compiler ownership and support areas
------------------------------------

The summary uses explicit headers: "Added code LOC (excluding comments)",
"Removed code LOC (excluding comments)" and "Added nonblank lines (including
comments)". The compiler-only breakdown groups the same net delta by scope
(global/shared, named sets, mixed, or unclassified) and support area:
assembly/MC, builtins/intrinsics, instruction definitions/intrinsic selection,
code generation/lowering, legalization, ISA/register integration, scheduling,
and other/unclassified. These areas describe the producer, not achieved support
coverage; scalar/SIMD code is not automatically distinguished.

New generated patches capture ``provenance`` in the settings: producing pass,
model, sets, configured extensions and instruction inputs. Explicit instruction
artifact ownership is also retained for instruction definitions and patterns,
including combined per-set TableGen output. ``instructions`` lists generation
inputs; ``emitted_instructions`` and ``artifact_owners`` identify explicitly
recorded outputs. Generation inputs can include instructions that were skipped;
they must not be interpreted as successful instruction coverage.

Each applied patch records ``applied_commit``. The report uses Git blame to
attribute net added lines to their last modifying patch. For removed lines,
reverse blame follows a linear patch history to the deleting commit. When that
cannot be established, deletion ownership is unclassified. Explicit
artifact ownership narrows multi-set commits where possible. A joint patch
is counted once, not once per contributing set. Combined-stage application
records all participating patches and reports mixed ownership/support where
individual ownership cannot be resolved. This measures surviving net changes,
not the sum of patch sizes or development effort.

Manual patches can declare the same metadata, for example::

  patches:
    - name: custom_selector
      target: llvm
      file: custom.patch
      provenance:
        scope: set-specific
        support_area: Code generation / lowering
        sets: [XExample]
        extensions: [XExample]
        instructions: [XExample/MY_INSN]

Without recorded ownership (including older runs, original base lines and local
uncommitted edits), scope is Unclassified. Support area falls back to coarse
file-path classification. Ownership is never guessed from instruction spelling.
Reports do not claim generated-only attribution. The recorded base may already
include earlier patches, which remain outside the net delta.

``loc.json`` (schema version 2) includes patch provenance, per-file attribution
and ``compiler_breakdown``. ``loc-compiler_breakdown.csv`` exposes each
file/scope/support-area/patch bucket. Summing its three line-count columns
reproduces the compiler totals; file counts remain in the original table because
one file can contain several ownership buckets. Missing source provenance or
LLVM baseline is reported as unavailable, never as a zero measurement.

Generator-infrastructure exclusions
-----------------------------------

By default, the accounting view excludes the PatternGen tool/pass and recorded
``pattern_gen_support`` integration edits. The unfiltered source-delta table is
always retained. Configure this in an input YAML file::

  source_metrics:
    exclude_generator_infrastructure: true
    exclude_patches: []
    exclude_paths: []

Set ``exclude_generator_infrastructure: false`` to count the tool/pass again.
``exclude_patches`` accepts exact patch names; ``exclude_paths`` accepts
repository-relative shell-style glob patterns. These options change only the
LOC accounting, never the source tree, build targets, installed binaries or
availability of PatternGen for reruns. This avoids an additional rebuild merely
to remove the generator from the measurement.

Default path exclusions cover ``llvm/tools/pattern-gen/`` and the known
PatternGen implementation/header files in ``llvm/{include,lib}/CodeGen/GlobalISel``.
Recorded generator-infrastructure patch ownership also excludes integration
lines in shared files. The ``pattern_gen_backend_support`` patch, runtime
register classes/legalization/selection hooks, and emitted matcher tables remain
counted. No blanket exclusion of all changes originating in the CDSL2LLVM fork
is made: some of those changes are required by the final compiler.

New ``pattern_gen_support`` patches explicitly carry
``provenance.role: generator-infrastructure``. Other patches can use that role
when all their edits are generation infrastructure. Ambiguous combined commits
are retained rather than dropping unrelated runtime code. Older runs without
patch commit provenance can exclude dedicated tool paths, but cannot reliably
separate integration edits in shared files; the report warns about this limit.

``loc-compiler_summary.csv`` records Included and Excluded totals.
``loc-compiler_breakdown.csv`` retains all buckets, with ``excluded`` and
``exclusion_reason`` columns. Included plus excluded must equal the unfiltered
compiler total for each LOC column. The Markdown scope/support table shows only
included buckets; test counts remain separate and unfiltered.

Reproducible, synthetic examples (not measured CORE-V results) live in
``docs/examples/source-size/summary.md``, ``loc-compiler_summary.csv`` and
``loc-compiler_breakdown.csv``. Regenerate them from the repository root with::

  python docs/examples/source-size/generate.py

The example creates a temporary Git repository and runs the actual report
writer; it does not build LLVM.

Source-language breakdown
-------------------------

Compiler accounting is also split by TableGen, C++ and Other, independently of
scope and support area. ``.td`` files count as TableGen; ``.cpp``, ``.cc``, ``.h``
and ``.inc`` count as C++ (including LLVM headers and generated include fragments).
All other recognized source files, including CMake, Python, C and LLVM IR, count
as Other. This is classification by file, not parsing of embedded languages.
For example, C++ fragments inside TableGen files remain TableGen.

The CI summary contains a language table for Included and Excluded LOC, and a
language column in the scope/support-area table. ``loc-compiler_languages.csv``
exports the language totals; ``loc-compiler_breakdown.csv`` and the per-file JSON
also include ``language``. Language totals reconcile separately with Included
and Excluded totals. The synthetic examples include this additional CSV.

The compiler file-count table and ``loc-compiler_file_languages.csv`` report
added, modified and deleted tracked files per language. ``Unfiltered`` rows are
language totals. The other rows partition each total into ``Included only``,
``Excluded only``, ``Mixed`` (both kinds of changed lines in the same file), and
``No counted lines`` (for example a blank-only edit). Each file appears once in
this partition regardless of how many patch/scope/support buckets it contains.
Test files are excluded from this compiler table. File statuses are relative to
the recorded base, just like the unfiltered file totals.
