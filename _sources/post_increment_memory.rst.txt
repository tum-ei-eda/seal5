Post-increment memory contracts
===============================

``models.<model>.riscv.post_increment_memory`` enables native Seal5 generation
of scalar RV32 SelectionDAG and GlobalISel indexed loads and stores. It is an
explicit semantic contract: the instruction accesses memory at the original base and then writes
``base + offset`` to its tied writeback result. Seal5 does not infer that contract
from instruction names or from arbitrary CoreDSL behavior.

For example, a word load with a signed twelve-bit byte increment can declare::

  models:
    Example:
      riscv:
        xlen: 32
        post_increment_memory:
        - instruction: LOAD_UPDATE
          set_name: Example
          kind: load
          memory_bits: 32
          value: rd
          base: rs1
          writeback: rs1_wb
          offset: imm12
          offset_kind: simm12
          extension: none
      extensions:
        Example:
          vendor: true

The model must contain the named instruction and declared extension. A load's
inputs must be ``base, offset`` and outputs ``value, writeback``; a store's inputs
must be ``value, base, offset`` and output ``writeback``. All value and address
operands must be GPRs, and ``base`` must be tied to ``writeback``. The declaration
asserts that the instruction has no additional unmodeled effects. Seal5 rejects
conflicting load/store flags, control-flow effects, and implicit register effects.

Supported memory widths are 8, 16, and 32 bits. Narrow loads require ``extension:
sign`` or ``zero``; word loads and stores use ``none``. The offset is measured in
bytes and can be ``simm12`` or ``register``. Immediate mappings require the actual
32-bit RISC-V I-format load or S-format store immediate layout, allowing Seal5 to
emit the correct relocation operand and instruction format metadata. Other
immediate layouts are rejected. Register-only mappings need no immediate format.

Seal5 generates feature-guarded legalization, indexed-address matching, direct
SelectionDAG opcode selection, and a post-indexed addressing preference.
GlobalISel reuses LLVM's generic indexed-memory combines, with generated
legality rules, GPR bank mappings, and instruction selection. It
preserves machine memory operands and keeps unconfigured instructions and native
LLVM extension paths intact. Partial contracts are supported: an immediate-only
mapping will not create indexed nodes for unsupported increments. Generated
backend hooks are installed during phase 5, after the instruction definitions.
No vendor-specific LLVM patch is required. The source integration is checked on
LLVM 22 and 23 and fails if required function anchors are unrecognized.

XCoreVMem enables all sixteen load/store post-increment contracts through
``examples/corev/cfg/post_increment.yml``. Its regression tests cover immediate and
register increments, native XCVmem, and extension-disabled/RV64 configurations.
GlobalISel uses the same contracts, including register updates. The combine
rejects pre-indexing, volatile and atomic accesses, unsupported types and offsets.
LLVM's generic combine checks pointer uses and instruction ordering. Register
offset computations must dominate the memory operation; this implementation does
not hoist arithmetic across memory accesses. An increment produced by the load
itself is explicitly rejected. Immediate forms are preferred when the increment fits; register forms handle other offsets
when configured. The generated selection preserves memory operands and enforces
the configured tied base/writeback constraint.

Use ``-global-isel -global-isel-abort=1`` to test strict GlobalISel selection.
``-global-isel-abort=2`` permits function-level SelectionDAG fallback on a
GlobalISel failure; an optimization missed by GlobalISel does not trigger fallback.
Compile and selection tests do not establish benchmark runtime correctness.
