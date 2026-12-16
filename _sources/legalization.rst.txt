Shared instruction legalization
===============================

Use top-level ``riscv.legalization.common`` for rules that apply to both
SelectionDAG (``dagisel``) and GlobalISel (``gisel``)::

  riscv:
    legalization:
      common:
        ops:
        - name: [SMIN, SMAX, UMIN, UMAX]
          types: [v2i16, v4i8]
          onlyif: HasGPR32V
          xlen: 32
          action: legal

This is an example of a target-support assertion, not a recommendation to
mark all packed operations legal. Both selectors need matching instruction
patterns, and the vector types themselves must be supported. Legality does
not supply selection patterns, custom lowering handlers, or TTI costs.

``name``, ``types`` and ``onlyif`` accept a string or a list. Feature guards
are conjunctive, and use the same subtarget accessor spelling as existing
GISel rules (``HasGPR32V`` becomes ``hasGPR32V()``). ``xlen`` optionally
restricts a rule to RV32 or RV64. The default action is ``legal``;
``lower`` emits SelectionDAG ``Expand`` and GISel ``lowerFor``. These request
each selector's expansion machinery; they do not promise identical lowered
code. ``custom`` requires an implemented handler in each affected selector.

Supported common operation names are ``ADD``, ``SUB``, ``MUL``, ``AND``,
``OR``, ``XOR``, ``SMIN``, ``SMAX``, ``UMIN``, ``UMAX``, ``CTPOP``, ``BSWAP``,
``BITREVERSE``, ``ROTL`` and ``ROTR``. For rotates, each configured type
applies to both the value and the amount in GlobalISel. For example,
``types: i32`` matches the pair ``(s32, s32)``. This also applies to
selector-specific ``G_ROTL`` and ``G_ROTR`` rules. SelectionDAG uses the
value type. The other shared operations have one GlobalISel type index.
Shifts, conversions, memory operations, and zero-count
operations are not yet supported by the common schema. Unknown common
operations are errors, never silently skipped. Types use LLVM spelling,
for example ``i32``, ``v2i16``, ``v4i8``; legacy ``s32`` means ``i32``.

Selector-specific overrides
---------------------------

Keep an override explicit when support differs::

  riscv:
    legalization:
      common:
        ops:
        - name: SMAX
          types: v2i16
          onlyif: HasGPR32V
          xlen: 32
      gisel:
        ops:
        - name: G_SMAX
          types: v2i16
          onlyif: HasGPR32V
          xlen: 32
          action: lower

The override replaces the common rule for the same operation, type, guards
and XLEN. Common rules follow generated semantic-operation defaults;
selector-specific rules follow common rules. Later applicable rules win.
Conflicting duplicate keys within one group are rejected. Keep more specific
rules after general rules within a group. Existing ``gisel.ops`` configuration
remains selector-specific; it is not implicitly promoted to both selectors.
Selector-specific opcodes may use ``ISD::`` or ``TargetOpcode::`` prefixes.
They still use this schema's single-type form, not arbitrary LLVM rule APIs.
Place user rules at the top level, not under ``models``.

Seal5 installs DAG rules at the end of its constructor so native defaults
cannot overwrite them. GISel rules precede native rules. Chained shared
GISel builders touched by user rules are split into per-opcode builders,
preserving their original chains. Unrecognized named shared builders fail
explicitly instead of aliasing user rules; older min/max builders reuse
Seal5's version-aware legalizer-split transformation.

Optional word operations
------------------------

Use the following options when optimized IR and the selector need a common
representation for a pattern. Both default to false. The feature predicates
and XLEN come from the corresponding legalization rule::

  riscv:
    legalization:
      common:
        ops:
        - name: [ROTL, ROTR]
          types: i32
          xlen: 32
          onlyif: HasVendorExample
          canonicalize_rotates: true
        - name: BITREVERSE
          types: i32
          xlen: 32
          onlyif: HasVendorExample
          gisel_min_scalar: true

``canonicalize_rotates`` requires a legal pair of word rotates in a single
rule with explicit XLEN (``i32`` on RV32 or ``i64`` on RV64). Seal5
generates a SelectionDAG preprocessing step and a GlobalISel post-legalizer
combine. Constant right rotations become left rotations by the complementary
count modulo XLEN. This preserves matches for expressions such as XORs of
rotations even if the input IR uses the other direction. Variable counts
keep their direction. A selector-specific override that replaces one member
of the pair disables the combine for that key. The generated source targets
the LLVM 22 RISC-V combiner layout and requires the expected insertion points.

``gisel_min_scalar`` appends ``minScalar(0, Ty)`` to the guarded GlobalISel
legality rule. It applies to all narrower scalars. For example, LLVM can
implement an eight-bit reversal with a word reversal and a shift. This option
requires a legal integer operation with one type index, one scalar width and
an LLVM widening implementation. SelectionDAG keeps its normal type
legalization. A shared rule can use the option, as can a GlobalISel override.

RISC-V register intrinsics
--------------------------

On LLVM 21 through 23, Seal5 emits GlobalISel legalization cases alongside
direct TableGen intrinsic patterns with a single XLEN-sized GPR result and
zero or more XLEN-sized GPR inputs. The cases check the intrinsic ID, the
target XLEN and the extension predicate. This also covers side-effecting
intrinsics, which reach the legalizer as ``G_INTRINSIC_W_SIDE_EFFECTS``.
Immediate operands, register pairs and other signatures are excluded.
Disabling intrinsic pattern generation also disables these cases.

The insertion site is in ``RISCVLegalizerInfo::legalizeIntrinsic``. When
reusing a prepatched source tree from before this change, refresh phase
zero with ``PREPATCHED=0`` to install the ``riscv_legal_intrinsics`` marker.

Explicit semantic mappings
--------------------------

The initial semantic mapping supports scalar GPR population count::

  models:
    MyBitOperations:
      extensions:
        MyBitOperations:
          vendor: true
      riscv:
        operations:
        - operation: ctpop
          type: i32
          instruction: SEAL5_MY_POPCOUNT
          set_name: MyBitOperations

This contract asserts that the instruction computes pure population count.
Seal5 emits a ``ctpop`` TableGen pattern, marks the instruction free of side
effects, and generates guarded legality defaults for both selectors. The
feature predicate comes from the declared extension; XLEN comes from the
mapping type. Only one untied GPR input and output are accepted, and explicit
memory/control effects or implicit register uses/defs are rejected.

``selectors: [dagisel]`` or ``[gisel]`` can restrict generated legality defaults.
The TableGen pattern remains available to LLVM's import machinery; this field
is not an instruction-selector exclusion predicate. Explicit legalization
rules can override the defaults. This is a user-provided semantic contract,
not automatic proof of equivalence or inference from a CoreDSL helper body.
The CORE-V demo config uses this mapping for ``SEAL5_CV_CNT``.
