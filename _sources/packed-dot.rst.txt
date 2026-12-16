Generated packed-dot selection
==============================

Modern LLVM 22/23 builds can opt into a semantic dot contract. The following
example maps an extension's plain and accumulating signed byte dots::

  models:
    MyPacked:
      extensions:
        MyPacked:
          vendor: true
          backend_features: [FeatureGPR32V]
      riscv:
        operations:
        - operation: dot
          type: i32
          set_name: MyPacked
          instruction: MY_DOT_S8
          accumulating_instruction: MY_ACC_DOT_S8
          operands: [lhs, rhs]
          accumulator: acc
          lanes: 4
          lane_width: 8
          signedness: [signed, signed]
          selectors: [dagisel, gisel]

Instruction and operand names refer to the converted Seal5 model. Both
``accumulating_instruction`` and ``accumulator`` can be omitted for a plain
DOT-only extension. The initial implementation supports four byte lanes or
two halfword lanes packed into two 32-bit GPRs, returning an i32 sum modulo
2^32. Each operand has its own ``signed`` or ``unsigned`` interpretation.
The contract asserts pure, nonsaturating arithmetic; it is not inferred or
proved from the instruction behavior. Memory effects, implicit register
uses/defs, incompatible register operands and unrelated ties are rejected.
An accumulator tied to the output is supported, as is an untied accumulator.

Generated support
-----------------

Seal5 generates a target SDNode per lane/signedness signature, a feature-guarded
pre-legalization combine, and patterns for the configured instructions.
The combine recognizes ``vector.reduce.add(mul(extend(a), extend(b)))`` with
32-bit product lanes. It keeps a semantic dot node visible to instruction
selection, allowing a generated ``add(acc, dot(a, b))`` pattern to select an
accumulating instruction. The outer addition can have either operand order.

The lowering uses GPR32V, RV32 and extension guards, and defers to the existing
path when RVV is active. It does not mark every vector reduction legal or
change vectorization costs. Narrow-wrapping products followed by widening
are excluded: they are different arithmetic. An accumulating pattern requires
a single-use dot, so sharing the dot result does not duplicate its work or
lose the unaccumulated value. A live accumulator remains protected by the
instruction's normal operand/tie constraints.

There are no CORE-V instruction names in the generator. The modern CORE-V
demo includes ``examples/corev/cfg/XCoreVSimd.yml``, mapping signed/unsigned byte and
halfword DOT/SDOT pairs. Other targets use the same generator with their own
names, predicates and encodings. Existing PatternGen-generated scalar
patterns remain available. No change to PatternGen is required for this
explicit-contract implementation; automatic semantic inference is separate.

Selector coverage and validation
--------------------------------

Both selectors can be requested together or independently. SelectionDAG uses
semantic SDNodes and generated TableGen patterns. GlobalISel uses generated
early selection in both its optimized and O0 pre-legalizer passes. It recognizes
the widening multiply/reduction before scalarization, emits the configured
instruction with model-derived operand order, and isolates its classed GPR
operands and result from generic values with copies. Later combines can therefore
replace generic loads, bitcasts and PHIs without conflicting register classes.
The copies are eligible for normal coalescing; final instruction constraints
are applied after the pre-legalizer combines finish. The CSE cache is invalidated when
selection or register constraints change its inputs. Accumulations are considered before plain dots.
Generated semantic-node TableGen patterns remain ``GISelShouldIgnore`` because
the GlobalISel path does not import these SelectionDAG nodes.

When GlobalISel dot mappings are enabled, unmatched ``G_VECREDUCE_ADD`` operations
receive a generic scalarization fallback. This removes the reduction legalization
blocker without declaring an unsupported vector operation legal. It does not
promise support for every vector producer or every vector type. Merely adding
the fallback would lose the direct packed-dot opportunity; early recognition
preserves it. No instruction names or encodings are hardcoded in the generator.

Executable validation uses isolated incremental builds of LLVM 22.1.8 and
23.1.3, with strict GlobalISel fallback rejection and machine verification. The tests cover
ordinary dot, accumulator on either side of ADD, shared dot results, live
accumulators, vector loads with loop PHIs, extension guards, and narrow-wrapping
negative cases. Bounded
arithmetic checks are not an ISS run or whole-benchmark performance evaluation.

For optional TableGen validation in the Python tests, set
``SEAL5_TEST_LLVM_TBLGEN`` and ``SEAL5_TEST_LLVM_INCLUDE`` to an existing
LLVM installation. These tests never download or rebuild LLVM.
