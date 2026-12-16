Custom registers and unused operands
====================================

Register handling and unused operand handling are independent. This example
uses one shared register for all commands in the ``XDemo`` extension.

.. code-block:: yaml

   models:
     demo:
       extensions:
         XDemo:
           custom_registers:
             mode: state
             state_register: DemoState
   passes:
     overrides:
       detect_inouts:
         allow_unused_operands: true

Register dependencies
---------------------

Choose a mode for each extension that accesses custom architectural registers.
Omitting ``custom_registers`` preserves the existing register handling.

* ``implicit`` marks accesses as side effects without generating register
  dependencies for the custom registers.
* ``explicit`` generates LLVM ``Uses`` for reads and ``Defs`` for writes.
  A scalar is named ``<extension>_<register>`` and each bank element is named
  ``<extension>_<bank>_<index>``. A variable index can select any element.
  A variable-index write also reads the bank to preserve unselected elements.
* ``state`` gives every instruction that touches a custom register both a use
  and a definition of one shared register, even for read-only accesses.
  This orders all such commands. The name defaults to
  ``<extension>State``. Set ``state_register`` to override it. Use distinct
  names across input models.

All three modes mark affected instructions and their intrinsics as having
side effects. Seal5 skips automatic pattern generation for these instructions.
Instructions that only access standard registers keep their usual behavior.
Existing dependencies such as CSR accesses are preserved.

Seal5 declares and reserves the generated registers automatically. No custom
scheduling profile or manual LLVM patch is required. When using the RISC-V
scheduling backend for stateful commands, choose ``state`` and configure one ``i32`` result
per intrinsic. Seal5 infers the shared register and side effects from the
instruction. An explicit intrinsic ``state_register`` must agree with the
extension policy for that instruction.

Unused operands
---------------

By default Seal5 rejects unused operands. Enable
``passes.overrides.detect_inouts.allow_unused_operands`` to remove unused
arguments in the transformed model. The standalone ``detect_inouts`` pass
accepts ``--allow-unused-operands``.

For example, if an instruction declares ``rd, rs1, rs2`` and ignores ``rs2``,
the generated assembly takes only ``rd, rs1``. The encoding fixes every bit of
``rs2`` to zero. Encodings with nonzero bits in that field no longer match the generated
instruction. CoreDSL source files remain unchanged. Use the reduced operand
list in manually configured intrinsics and assembly aliases.

Seal5 rejects duplicate encodings created by the rewrite. It also reports an
error if a single comma-separated assembly argument combines used and unused
fields, since removing that argument would discard a required operand.
