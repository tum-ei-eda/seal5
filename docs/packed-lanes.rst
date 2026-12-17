Packed-lane construction and insertion
======================================

``models.<model>.riscv.packed_lanes`` maps vector construction and constant-index
insertion to explicitly described instructions. The generator is independent of
vendor instruction names; the CORE-V demo supplies one example. It currently
supports RV32 packed ``v4i8`` and ``v2i16`` values in GPR32V registers. RV64 and
RVV retain their existing lowering. The target must already support these packed
types and their ordinary fallback lowering.

Example for an instruction packing two halfwords::

  models:
    MyModel:
      extensions:
        MyExtension: {vendor: true}
      riscv:
        packed_lanes:
        - set_name: MyExtension
          lanes: 2
          lane_width: 16
          build:
          - instruction: MY_PACK
            operands: {high: 1, low: 0}
          insert:
            instruction: MY_INSERT
            operands: {value: 0}
            preserve: old
            index: lane

``operands`` maps instruction input names to destination lane numbers. Lane zero
occupies the least significant bits. Each input contributes its low
``lane_width`` bits. A build recipe writes every lane exactly once; a partial
step must declare ``preserve``, the input retaining all unwritten lanes. That
input must be tied to the instruction's sole GPR output. Input order is taken
from the transformed instruction model, not YAML key order.

An insertion contract has one value input mapped to zero, a tied preservation
input, and an unsigned immediate index spanning the lane range. Here zero means
the sole input value; the actual destination lane comes from the IR index.
These mappings assert instruction semantics: the generator validates operand
classes, ties, lane coverage and side-effect metadata, but does not prove the
mapping against arbitrary CoreDSL behavior.

Both SelectionDAG and GlobalISel use the contracts. Constant vectors, splats,
and construction directly from extracted lanes keep their existing paths to
preserve constant materialization and shuffle matching. Dynamic insertion
indices also retain their existing lowering. The generated TTI estimates a
supported constant insertion at one instruction and a full construction from
distinct nonconstant scalars at the recipe length; these are instruction-count
estimates, not measured latencies. Existing estimates remain for other shapes.

The CORE-V configuration enables byte construction with ``PACKLO_B`` followed by
``PACKHI_B``, halfword construction with ``PACK``, and constant insertion with
``INSERT_B``/``INSERT_H``. Removing ``packed_lanes`` disables this generated
lowering and its cost adjustments without disabling the dot policy. Removing
only ``build`` or ``insert`` disables that operation. Regenerate from the same
clean LLVM base when comparing configurations; deleting a setting does not undo
patches already applied to a generated tree.

The generated phase-5 patch records its contributing sets and instructions for
LOC reporting. It does not add extraction or general shuffle contracts.

For performance measurements, compare the same compiler policy with and without
these mappings, keeping the signed-extract fix, dot policy, broader TTI policy,
benchmark inputs and alignment flags identical. Verify generated code first,
then compare numerical results, cycles and code size. Do not infer a benchmark
speedup merely from the reduced instruction count of construction microtests.
