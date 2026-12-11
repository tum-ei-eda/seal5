Test coverage and validation evidence
=====================================

Coverage is based on the latest recorded test attempt, not a filesystem scan.
An absent entry means no test result was recorded; it does not prove that no
file exists in a source checkout. ``expected_file`` gives the canonical naming
convention; recognized manual mnemonic names can differ.

The existing ``coverage`` column measures presence against the requirement
policy. It must not be interpreted as passing validation. Detailed CSV and
Markdown reports additionally list ``test_files``, ``validation`` and the
pass/fail/unsupported counts. A failed test remains failed; an unsupported test
is not counted as passing. Mixed passing and unsupported tests are ``partial``.

LLVM-IR code generation has separate ``sdag_validation`` and
``gisel_validation`` columns. Legacy combined-selector files remain unclassified:
the report cannot infer which selector ran from their names. A passing legacy
file therefore does not imply separately measured selector coverage.

Compact reports include ``n_missing_required`` and ``missing_required_files``.
Codegen coverage is one requirement satisfied by any C, LLVM-IR or MIR input
test (``test_fmt=c|ll|mir``). These formats are alternatives, not three separate
requirements. ``observed_formats`` and ``test_files`` preserve the actual evidence.
Selector-specific states remain informational when the requirement is satisfied
by a C/MIR or legacy combined-selector test.

Symbolic immediate operands are tested using constant-input copies of the semantic
LLVM IR. Production TableGen patterns and source IR remain unchanged. Values up
to six bits are enumerated; larger domains use boundaries, zero, and powers of
two and their neighbors. Multi-operand products are capped at 256 variants,
using deterministic samples when enumeration exceeds the cap. LLVM O3 runs
before selection, including simplification of encoded assumptions. Impossible
or poison-only variants are excluded and recorded, never counted as passes.
This sampling does not establish exhaustive coverage of wider domains.

Each invocation writes a ``.test-generation.json`` manifest with selected
constants, excluded variants and generation status/reason. PatternGen CSV and
Markdown reports include generation status, reason and variant count. Coverage
reports use these manifests through the run's PatternGen measurements to
distinguish generation failures/skips from generated tests without execution
results. Old runs without this evidence remain unclassified.

Exact mnemonic checks remain the default. Recognized identity cases validate
writeback. Packed immediate add/sub and supported aliases use the bounded
semantic interpreter, reporting exact and equivalent variant counts separately.
Unknown aliases fail closed. These checks are not a formal ISA proof.

The feature follows the existing ``generate_tests`` setting. Constant-input
tests currently require one register output and no memory effects; unsupported
shapes are reported as skipped. Comparison checks include values immediately
around the selected threshold to reject off-by-one aliases. Exact versus
validated-equivalent counts appear in semantic-checker output; lit pass/fail
remains the coverage report's execution evidence.
