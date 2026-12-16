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
The report does not yet attribute compiler LOC to individual generators or
classify scalar versus SIMD code. Missing source provenance or LLVM baseline is
reported as unavailable, never as a zero measurement.
