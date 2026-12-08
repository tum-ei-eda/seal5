Assembly aliases
================

Supply aliases in a YAML input alongside the CoreDSL descriptions. An alias
reuses an existing instruction's encoding and behavior. It creates neither a
new instruction nor an intrinsic. Multi-instruction pseudos are not supported.

.. code-block:: yaml

   assembly:
     instruction_aliases:
       - set_name: XCoreVMac
         target: CV_MULUN
         mnemonic: cv.mulu
         operands: [rd, rs1, rs2]
         fixed: {Is3: 0}
         emit_priority: 0
     mnemonic_aliases:
       - set_name: XCoreVAlu
         target: CV_SLE
         mnemonic: cv.slet

``target`` is the original CoreDSL instruction identifier. Conversion prefixes
apply automatically to the alias mnemonic and its target. The current CORE-V
example therefore accepts ``seal5.cv.mulu rd, rs1, rs2`` as
``seal5.cv.mulun rd, rs1, rs2, 0``. A final, prefixed target identifier is also
accepted, but the alias mnemonic must be supplied without that prefix.

``operands`` gives the comma-separated assembly operand order, using canonical
operand names. Each target operand must occur exactly once in either this list
or ``fixed``. Fixed operands must be integer immediates within their type's
range. Register classes, immediate types, tied operands, extension predicates
and XLEN restrictions come from the canonical instruction. This initial schema
does not describe custom punctuation, renamed operands or fixed registers.

``emit_priority`` defaults to 1. Zero accepts assembly input but keeps canonical
output. Positive priorities permit alias printing when the fixed operands match;
a higher priority wins over lower-priority aliases. ``no-aliases`` printing
retains the canonical instruction. Mnemonic aliases only change accepted input
spellings; printing uses the canonical mnemonic.

Aliases are validated when settings are applied and again before LLVM instruction
generation. Duplicate aliases within a set, canonical-mnemonic conflicts,
unknown targets and invalid operand mappings are errors. Entries for sets absent
from an input model are ignored, allowing one configuration to cover multiple
CoreDSL inputs. Aliases whose targets were filtered out are omitted.

``filter.aliases.keep`` and ``filter.aliases.drop`` accept regular expressions
matching either source or prefixed alias mnemonics. Drop takes precedence.
For example:

.. code-block:: yaml

   filter:
     aliases:
       drop: ['cv\.mulu$']

The CORE-V example loads ``examples/corev/cfg/aliases.yml``. It contains four
zero-normalization multiply aliases (``cv.mulu``, ``cv.mulhhu``, ``cv.muls``,
``cv.mulhhs``) and the two spelling aliases ``cv.slet`` and ``cv.sletu``.
Its multiply aliases use priority zero to retain the canonical output expected
by the existing opcode-selection tests.
