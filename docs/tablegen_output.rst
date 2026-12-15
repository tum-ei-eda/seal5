Per-set TableGen output
======================

Seal5 can publish instruction definitions and generated selection patterns in
one file per instruction set, instead of one file per instruction. Enable this
in the input YAML configuration::

  passes:
    overrides:
      riscv_instr_info:
        split: false
      behav_to_pat:
        split: false

For a set named ``XExample``, the generated LLVM patch then adds::

  llvm/lib/Target/RISCV/seal5/XExampleInstrInfo.td
  llvm/lib/Target/RISCV/seal5/XExamplePatterns.td

The existing ``seal5/XExample.td`` entry point includes these files. Instruction
definitions retain their intrinsic/semantic patterns and aliases; extracted
selection patterns are in the separate Patterns file. If the optional format
writer is enabled, formats go into ``XExampleInstrFormats.td`` and are included
before patterns. Empty sets and sets without successfully extracted patterns
do not receive empty files.

The LLVM 22/23 CORE-V demo selects this layout in ``examples/corev/cfg/corev.yml``.
Other flows retain the existing default. Set both options to ``true`` to restore
instruction-specific published files. The writers' standalone ``--output`` is
a directory in both modes; ``--splitted`` selects instruction-specific output.

Extraction still uses instruction-specific temporary CoreDSL, LLVM IR, MIR and
TableGen files. This preserves diagnostics, metrics, parallel extraction and
generated tests. Only successful artifacts in the current patch index are
combined; leftover temporary files are not included. Test files and experimental
direct GlobalISel C++ matcher artifacts keep their existing layout.

The enclosing ``pattern_gen`` pass can also use ``split: false``: its extraction
steps remain split internally and its TableGen output is combined. An explicit
``behav_to_pat`` override takes precedence for that subpass.

Use a fresh LLVM destination or the normal reset/regeneration workflow when
changing layouts. This option does not migrate or delete files in an already
patched LLVM tree. The patch stages and include order are unchanged: instruction
definitions precede selection patterns.
