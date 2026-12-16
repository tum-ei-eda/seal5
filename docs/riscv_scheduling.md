# Optional custom-instruction scheduling PoC (LLVM 22)

Seal5 can generate scheduling models for stateful, register-only RISC-V custom
instructions while retaining an existing CPU model's ordinary instruction
latencies. Add a `scheduling` section to the input YAML configuration. The
`riscv_scheduling` generation pass emits phase-2 patches automatically, including
when pattern generation is disabled. An absent section or `enabled: false`
produces no changes. Disable any equivalent manual reservation patch when this
backend is enabled.

## Configuration

```yaml
scheduling:
  schema_version: 1
  baseline: rocket
  namespace: Example
  post_ra: true
  register_only: true
  resources:
  - name: CommandGate
    units: 1
    buffer_size: 0
  - name: Engine
    units: 1
    buffer_size: 0
  profiles:
  - name: Async
    tune: example-async
    provenance:
      source: measurements.json
    classes:
    # Supply measured values here; the placeholders below are not valid input.
    - name: MAC
      matches: [CUSTOM_MAC_*]
      response_latency: RESPONSE_LATENCY
      state_latency: NEXT_COMMAND_DEPENDENCY_LATENCY
      resource_cycles:
        CommandGate: ADMISSION_INTERVAL
        Engine: ENGINE_OCCUPANCY
      cpu_blocking: false
    - name: Other
      matches: [CUSTOM_*]
      exclude: [CUSTOM_MAC_*]
      response_latency: RESPONSE_LATENCY
      state_latency: STATE_DEPENDENCY_LATENCY
      resource_cycles:
        CommandGate: ADMISSION_INTERVAL
```

All latency/occupancy placeholders must be replaced with positive integers.
Unknown timings, overlapping or uncovered instructions, undeclared resources,
and unsupported baseline/version layouts are errors. Provenance is carried in
Seal5 settings; it documents timing conventions and measured/analytical origins.
It is not interpreted as an automatic measurement import.

The scheduling backend requires `has_side_effects: true`, one `i32` result
and a `state_register` name per intrinsic. With
[`custom_registers.mode: state`](custom-registers.rst), Seal5 infers both
the side effects and the register name for instructions that access custom
registers. You can also specify them directly on each intrinsic. Every
configured intrinsic must match one instruction across the input models.
The native pass matches `set_name` exactly and `instr_name` case-insensitively,
then uses the instruction's original spelling in LLVM. It emits one scheduling
file and one include for the whole configuration. The current backend supports
one opaque use/def token per instruction, with conservative ordering.
It does not infer bank-specific dependencies. The regular instruction/intrinsic
writers generate side effects, non-speculatable intrinsics, and implicit state
uses/defs. This backend generates the reservation hook for those tokens.

The backend assigns two scheduling writes in definition order: the explicit CPU
result and the implicit state result. The latter has zero additional micro-ops;
the instruction still consumes one CPU issue slot. Result latency is distinct
from state-dependency latency and resource occupancy. For blocking commands,
`cpu_blocking: true` reserves the shared CPU issue resource for the response
interval. For asynchronous commands, it reserves one issue cycle while the
accelerator resources remain occupied. Intrinsic CFU acknowledgement timing
must not be presented as a validated CPU integration latency.

`register_only: true` explicitly requests movement of independent CPU memory
operations across stateful commands. The native pass rejects instructions with
inferred memory effects. The generated `isGlobalMemoryObject` policy is scoped
to the exact tuning targets and configured opcodes. It retains conservative
behavior around nonempty inline assembly, volatile/ordered/unmodeled operations,
and commands with memory effects. Calls delimit scheduling regions; ordinary
memory dependency edges and implicit state dependencies remain intact.
No intrinsic or machine side-effect property is removed.

## Baseline reuse and limits

The first adapter supports LLVM 22's Rocket file. It instantiates that checkout's
Rocket scheduling definitions with renamed records and a shared single-issue
resource reserved for one cycle by each normal instruction. Ordinary instruction latencies and occupancies are preserved;
the issue resource lets blocking custom commands contend with CPU issue.
Long divide/FP occupancies stay on their original pipeline resources and do not
occupy CPU issue for their entire execution. The adapter
checks expected layout and refuses unsupported versions rather than silently
patching a different file. It records the baseline source hash in generated
TableGen. This is controlled source-template reuse, not general TableGen model
inheritance, and does not establish Rocket as an accurate model of another CPU.

`InstRW` attaches the custom writes to the selected model, so original
instruction encodings and baseline `Sched<[]>` definitions remain unchanged.
Generated `RISCVTuneProcessorModel` entries provide `-mtune` names; ISA features
remain selected independently with `-march`.

This PoC does not support arbitrary scheduling reads/read advances, multiple
explicit outputs, multiple hidden-state outputs, dynamic latency variants,
out-of-order CPU adapters, or CoreDSL scheduling annotations. CoreDSL annotations
could later populate the same settings; implementation-specific profiles should
remain separate from ISA semantics. Model completeness remains Rocket's setting.
Scheduling metadata permits and scores motion; it does not guarantee an optimal
instruction order.

## Standalone patch generation

For an already generated Seal5 LLVM checkout, the backend can also emit a patch
without running the full flow:

```bash
python -m seal5.backends.riscv_scheduling.writer \
  --llvm /path/to/llvm-project \
  --config scheduling.yml --intrinsics intrinsics.yml \
  --output generated-scheduling.patch
```

Add `--apply` to write generated files without committing. Generation is
idempotent. Existing target-specific memory policy is retained for other tuning
targets. This standalone interface trusts the explicit register-only contract;
the native generation pass additionally checks the model's memory properties.
Reconfiguring an existing model updates generated files; disabling generation
does not uninstall already-applied patches. Use Seal5's normal patch lifecycle
or a fresh checkout for a baseline build.

## Measured CPU overlays and CPU-only profiles

A profile can now specify `cpu` to override selected ordinary scheduling writes
while reusing the rest of the baseline. This is separate from custom instruction
classes, so CPU effects can be compared with identical CFU timing:

```yaml
# Within one scheduling profile:
cpu:
  resources:
  - name: StoreGate
    units: 1
    buffer_size: 0
  writes:
  - name: WriteLDW
    latency: 3
  - name: WriteSTW
    latency: 1
    resource_cycles: {UnitMem: 1, Issue: 1, StoreGate: 2}
  - name: WriteIDiv
    latency: 35
    resource_cycles: {UnitIDiv: 34, Issue: 34}
  read_advances: {}
  provenance:
    source: cpu-only-characterization.json
```

These numbers describe the characterized VexRiscv configuration, not defaults
for every CPU. An omitted resource map retains the baseline write's resources
and occupancies. An explicit map replaces them, must include `Issue`, and may
use the adapter's named units or declared profile-local CPU resources. Separate
result latency and issue occupancy can describe a blocking operation whose
result becomes forwardable after independent CPU execution can resume.

`read_advances` can override existing baseline consumer read classes with
nonnegative advances. It does not create new reads or producer-specific
bypass variants. Unknown writes, reads, resources and unsupported layouts are
errors. CPU resources must not collide with baseline or CFU resource names.

A profile with `cpu_only: true` and no `classes` generates no custom instruction
scheduling mappings or register-only memory exception for that tuning name.
CPU-only configurations can omit intrinsic metadata in the standalone backend.
Opaque state tokens explicitly present in an input model are still reserved;
other profiles in the same configuration may retain their CFU mappings.

See the collaboration repository's `cfg/seal5/uarch/vex_measured.yml` for a
measured overlay alongside unchanged Rocket reference profiles. These overrides
are RV32/cache-hit scheduling costs, not a complete processor simulator.

### Delayed pipeline resources and CFU result forwarding

Profiles can opt into LLVM 22 interval reservations with `enable_intervals: true`.
Both CPU writes and custom classes accept `resource_acquire_cycles`, keyed by
resource name. `resource_cycles` retains its existing values as release cycles:
a reservation covers `[acquire, release)`, with acquisition defaulting to zero.
Explicit acquisitions require interval tracking, a declared reserved resource,
and `0 <= acquire < release`. Single-cycle late-stage reservations permit
pipelined loads; reserving an LSU for several cycles would not.

For nonzero acquisitions the LLVM 22 adapter also generates a small
`SubtargetEmitter.cpp` compatibility patch. LLVM's existing sequential resource
accounting only accepts repeated uses that start at zero. Multi-result
instructions (for example compressed stack pops) can repeat a delayed load
write even when the calibrated program uses only scalar RV32IM instructions.
The patch adds durations for equal delayed starts, so two `[2,3)` uses produce
`[2,4)`. Single reservations and repeated zero-start uses are unchanged.
Different acquisition cycles are rejected in either order, even when one use
starts at zero. Disjoint intervals remain unsupported. The patch is
version-checked, idempotent and only generated when delayed acquisitions are
configured. Validate both `-gen-riscv-target-def` and `-gen-subtarget` using an
assertions-enabled TableGen executable; a bootstrap `NATIVE` helper can have
assertions disabled even when the main build enables them.

Resources declared in `profile.cpu.resources` can also be used by that profile's
custom instruction classes. They are emitted once and remain private to the
profile. This supports a shared CPU/coproc admission abstraction without adding
semantic dependencies or changing instruction encodings.

`result_latency` optionally overrides a custom class's explicit GPR-result
latency. `response_latency` still describes acknowledgement and supplies CPU
issue occupancy only for blocking classes. `state_latency` remains a separate
opaque-state dependency. Existing configurations retain their original behavior.

`disable_memory_clustering: true` selects LLVM's existing RISC-V tuning features
`TuneDisableMISchedLoadClustering`, `TuneDisableMISchedStoreClustering`,
`TuneDisablePostMISchedLoadClustering`, and
`TuneDisablePostMISchedStoreClustering`. It changes scheduler policy only for that
tuning target. No custom scheduling pass or target-specific mutation is added.

LLVM 22's machine scheduler honors delayed reservations when `EnableIntervals`
is true. Its MCA `InstrBuilder` instead constructs resource segments starting at
zero and ignores `AcquireAtCycle`; MCA therefore cannot validate these interval
models. Validate fixed sequences with an interval-aware check and RTL, retaining
CPU-only throughput checks alongside CPU/coproc pairs.
