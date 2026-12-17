# SPDX-License-Identifier: Apache-2.0
"""Patch ownership captured at generation time, independently of patch names."""

from contextvars import ContextVar
from pathlib import Path

import yaml


_context = ContextVar("seal5_patch_provenance", default=None)


def support_area(producer):
    """Classify the producing pass, not an instruction's achieved support level."""
    if "legalizer" in producer:
        return "Legalization"
    if "intrinsic" in producer:
        return "Builtins / intrinsics"
    if any(key in producer for key in ("pattern", "behav_to_pat", "post_increment", "dot", "packed_lanes")):
        return "Code generation / lowering"
    if "instr_info" in producer:
        return "Instruction definitions / intrinsic selection"
    if any(key in producer for key in ("disass", "field_types")):
        return "Assembly / MC"
    if any(key in producer for key in ("features", "isa_info", "register", "set_td", "model_td", "seal5_td")):
        return "ISA / registers / integration"
    if "scheduling" in producer:
        return "Scheduling"
    return "Other / unclassified"


def run_with_provenance(handler, producer, model, *args, settings=None, **kwargs):
    """Set context inside each worker; never share mutable provenance between threads."""
    token = _context.set(dict(producer=producer, model=model, set_name=args[0] if args else None))
    try:
        return handler(model, *args, settings=settings, **kwargs)
    finally:
        _context.reset(token)


def capture(settings, patch):
    """Record the generation inputs; a multi-instruction patch retains all contributors."""
    if patch.provenance:
        return
    context = _context.get()
    if context is None:
        return  # Direct/manual callers can provide explicit provenance.
    producer, model = context["producer"], context["model"]
    sets, extensions, instructions = set(), set(), set()
    models = [model] if model is not None else []
    # These global passes collect extension-specific semantic mappings.
    mapping_key = {
        "riscv_dot": "operations",
        "riscv_post_increment": "post_increment",
        "riscv_packed_lanes": "packed_lanes",
    }.get(producer)
    if mapping_key:
        models = []
        for name, cfg in settings.models.items():
            if producer == "riscv_dot":
                rules = [m for m in (cfg.riscv.operations or []) if m.operation == "dot"] if cfg.riscv else []
            elif producer == "riscv_packed_lanes":
                rules = cfg.riscv.packed_lanes or [] if cfg.riscv else []
            else:
                from seal5.post_increment import mappings

                rules = mappings(settings, name)
            if rules:
                models.append(name)
            for rule in rules:
                sets.add(rule.set_name)
                extensions.add(rule.set_name)
                if producer == "riscv_packed_lanes":
                    for step in (rule.build or []) + ([rule.insert] if rule.insert else []):
                        instructions.add(f"{rule.set_name}/{step.instruction}")
                    continue
                instructions.add(f"{rule.set_name}/{rule.instruction}")
                if getattr(rule, "accumulating_instruction", None):
                    instructions.add(f"{rule.set_name}/{rule.accumulating_instruction}")
    for name in [] if mapping_key else models:
        model_settings = settings.models.get(name)
        declared = set(model_settings.extensions or {}) if model_settings else set()
        model_path = settings.models_dir / f"{name}.seal5model"
        if model_path.is_file():
            from seal5.model_utils import load_model

            obj = load_model(model_path)
            for set_name, definition in obj.sets.items():
                if context["set_name"] and set_name != context["set_name"]:
                    continue
                if not definition.instructions:
                    continue
                sets.add(set_name)
                instructions.update(f"{set_name}/{instr.name}" for instr in definition.instructions.values())
        else:
            sets.update([context["set_name"]] if context["set_name"] else declared)
        extensions.update(declared.intersection(sets))
    artifacts = []
    if patch.index and Path(patch.index).is_file():
        index = yaml.safe_load(Path(patch.index).read_text()) or {}
        artifacts = list(index.get("artifacts", []))
        for group in index.get("extensions", []):
            artifacts.extend(group.get("artifacts", []))
    artifact_owners = [a["provenance"] for a in artifacts if a.get("provenance")]
    exact_instructions = sorted({i for owner in artifact_owners for i in owner.get("instructions", [])})
    patch.provenance = dict(
        producer=producer,
        support_area=support_area(producer),
        scope="set-specific" if models else "global",
        models=models,
        sets=sorted(sets),
        extensions=sorted(extensions),
        instructions=sorted(instructions),
        granularity="semantic mappings" if mapping_key else "patch generation inputs",
        artifact_owners=[dict(path=a["dest_path"], **a["provenance"]) for a in artifacts if a.get("provenance")],
        emitted_instructions=exact_instructions,
    )


def commit_provenance(patches):
    """Retain combined-patch ownership without attributing every line to every set."""
    result = {}
    for patch in patches or []:
        if patch.applied_commit:
            result.setdefault(patch.applied_commit, []).append(
                dict(patch=patch.name, generated=patch.generated, **(patch.provenance or {}))
            )
    return result


def attribution(owners):
    """Return a disjoint scope/category bucket; ambiguous groups remain explicitly mixed."""
    if not owners or any(not owner.get("scope") for owner in owners):
        return "Unclassified", "Other / unclassified"
    sets = sorted({name for owner in owners for name in owner.get("sets", [])})
    scopes = {owner["scope"] for owner in owners}
    if scopes == {"global"}:
        scope = "Global / shared"
    elif scopes == {"set-specific"}:
        scope = "Sets: " + ", ".join(sets) if sets else "Set-specific (set unavailable)"
    else:
        scope = "Mixed global / sets: " + ", ".join(sets)
    areas = {owner.get("support_area", "Other / unclassified") for owner in owners}
    return scope, next(iter(areas)) if len(areas) == 1 else "Mixed support areas"


def owners_for_file(owners, path):
    """Use explicit artifact ownership to narrow multi-set patch commits."""
    result = []
    for owner in owners:
        artifacts = [a for a in owner.get("artifact_owners", []) if a["path"] == path]
        if artifacts:
            owner = dict(owner)
            for key in ("sets", "extensions", "instructions"):
                owner[key] = sorted({value for a in artifacts for value in a.get(key, [])})
            if owner["sets"]:
                owner["scope"] = "set-specific"
        result.append(owner)
    return result
