Extension settings views: opt-in proof of concept
================================================

``ExtensionSettingsView`` provides read-only extension configuration backed by
the canonical ``Seal5Model.settings`` dataclass tree. Existing materialized
``ExtensionsSettings`` remain the default. No instruction-level settings view is
introduced by this proof of concept.

Try the small example
---------------------

From the repository root, using the Seal5 Python environment:

.. code-block:: sh

   venv310/bin/python examples/settings_views_demo.py

This parses ``examples/settings_views/Views.core_desc``, converts it to a real
``Seal5Model``, binds extension views and demonstrates live updates, rejection
of nested writes, an independent mutable snapshot, and a pickle round trip.
It does not build or download LLVM. Artifacts are written to
``/tmp/seal5-settings-view-poc``; ``--output`` selects another directory.

Integration with the existing flow
----------------------------------

.. code-block:: yaml

   passes:
     overrides:
       process_settings:
         use_views: true

The first settings pass enables views; subsequent settings passes remember that
mode in the model. The same choice is available directly:

.. code-block:: sh

   python -m seal5.transform.process_settings.transform model.seal5model \
     --yaml settings.yml --views

``--no-views`` explicitly switches back to materialized settings. In pass
configuration, ``use_views: false`` also explicitly disables views.

How the binding works
----------------------

An instruction set's ``settings`` property creates a lightweight view from the
stored root reference and model key, plus the set's identity and source
attributes. It does not attach a copied extension dataclass. Lookups reselect
``root.models[model].extensions[set]`` on access, so replacing that nested node
does not leave an old view pointing to an obsolete copy.

Existing feature/architecture/version/description/predicate helpers are available.
The precedence retained by the PoC is:

1. A non-``None`` value in the extension's YAML dataclass.
2. The corresponding CoreDSL annotation, where supported.
3. The existing derived feature default and helper-method defaults.

``False``, zero, and explicitly empty collections are values, not fallback
requests. A configured RISC-V subsection can expose its architectural XLEN
default without writing that value back into the YAML tree. Global/model RISC-V
defaults still use the existing backend resolution; the view does not introduce
a new universal override/merge policy.

Nested dataclasses, mappings and sequences are read-only accessors too. Updates
must target the canonical dataclasses. For an independent, mutable snapshot:

.. code-block:: python

   view = model.sets["XViews"].settings
   print(view.arch, view.get_predicate(), list(view.riscv.features))

   model.settings.models["Views"].extensions["XViews"].arch = "xupdated"
   assert view.arch == "xupdated"

   independent = view.materialize()
   independent.riscv.features.append("zbb")

LLVM-IR and PatternGen extraction backends explicitly materialize the RISC-V
subsection where their existing mutable dataclass merge requires it. This keeps
the copying boundary visible rather than making an apparently read-only view
silently mutate canonical settings. Other read-only extension consumers can use
the view directly. Some consumers, including the intrinsic generator, still
read configuration directly from the root tree; this is a targeted integration,
not a completed configuration-access migration.

Serialization and compatibility
--------------------------------

The instruction set persists its root/scope binding, not the view or its transient
lookup closures. Python pickle memoization preserves the shared root identity.
``settings`` reconstructs wrappers on access after loading. Existing models with
a plain ``settings`` field remain readable; the property handles that layout.
Direct pickling of a view is rejected; persist the model or an explicit snapshot.
Assignment to ``set_def.settings`` retains the legacy replacement behavior and
detaches its view binding. To keep the binding live, update the canonical root
instead of replacing the entity's settings value.

No metamodel version bump is made for this opt-in experiment. Models containing
view bindings require a Seal5 version that understands them. Disable views with
this version before passing a model to older Seal5 installations. Removing a YAML
override makes a view resolve current source/default values; it intentionally
does not retain stale values from an earlier materialized merge.

Practical limits and assessment
--------------------------------

This is meaningful primarily as a consistency and ownership improvement: callers
can see where settings belong, canonical updates remain visible, and derived
defaults do not pollute the parsed configuration. It is not a demonstrated runtime
or memory optimization. Views add wrapper and lookup overhead, and the PoC has
not benchmarked that tradeoff.

Root replacement and scope renaming remain explicit operations. If
``model.settings`` is replaced as a whole, rebind via the settings pass (or
``set_def.bind_settings_view(new_root, model_key)``). If an entity is renamed,
update its canonical YAML key too. This PoC does not provide synchronization for
concurrent mutation; keep configuration stable while parallel generators run.
Extensions expecting a concrete dataclass can call ``materialize()``. A view is
not an ``ExtensionsSettings`` instance, and ``dataclasses.asdict(view)`` is not
supported.

Before making views the default, audit external consumers and define consistent
per-field override, list-merging and derived-value policies across all generators.
Instruction-level views can then select instruction-targeted records using the
same root/scope approach, without inventing a redundant per-instruction YAML
schema.

Validation
-----------

``tests/test_settings_views.py`` checks lookup precedence, explicit false/empty
values, nested immutability, live subtree replacement, independent snapshots,
model serialization and the legacy layout. It also compares emitted instruction
TableGen byte for byte between both modes. Extraction-backend tests exercise both
modes and verify that per-extension features do not leak across scopes.
