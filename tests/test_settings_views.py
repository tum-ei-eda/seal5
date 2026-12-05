# SPDX-License-Identifier: Apache-2.0
"""Live scoped lookups, read-only nested values, serialization and backend parity."""

from copy import deepcopy
from pathlib import Path
import pickle
import subprocess
import sys

import pytest

from seal5.model import Seal5InstructionSet, Seal5InstSetAttribute as SA, Seal5Model, SEAL5_METAMODEL_VERSION
from seal5.model_utils import load_model
from seal5.settings import ExtensionsSettings, RISCVSettings, Seal5Settings
from seal5.settings_views import ExtensionSettingsView, materialize_settings, settings_from_attributes

ROOT = Path(__file__).resolve().parents[1]


def instruction_set(name="Custom", attributes=None):
    # Minimal real metamodel entity: these tests exercise its property/binding.
    result = object.__new__(Seal5InstructionSet)
    result.name = name
    result.attributes = attributes or {}
    result.instructions = {"TEST": object()}
    result._xlen = 32
    result.settings = None
    return result


def model():
    settings = Seal5Settings.from_dict(
        {
            "models": {
                "Demo": {
                    "extensions": {
                        "Custom": {
                            "arch": "xcustom",
                            "vendor": True,
                            "experimental": False,
                            "requires": [],
                            "riscv": {"features": ["m"]},
                            "passes": {"overrides": {"extract": {"arguments": [1, 2], "enabled": False}}},
                        }
                    }
                }
            },
        }
    )
    result = Seal5Model(SEAL5_METAMODEL_VERSION, {}, {"Custom": instruction_set()}, {})
    result.settings = settings
    result.sets["Custom"].bind_settings_view(settings, "Demo")
    return result


def test_effective_values_and_existing_helper_methods():
    m = model()
    s = m.sets["Custom"]
    s.attributes = {SA.FEATURE: "XSource", SA.ARCH: "xsource", SA.EXPERIMENTAL: None, SA.VER: "1.20"}
    v = s.settings
    assert isinstance(v, ExtensionSettingsView)
    assert v.feature == "XSource" and v.arch == "xcustom"
    assert v.experimental is False and list(v.requires) == []
    assert v.get_feature() == "XSource"
    assert v.get_arch() == "xcustom" and v.get_attr() == "xcustom"
    assert v.get_version() == "1.20"
    assert v.get_description() == "RISC-V Extension"
    assert v.get_description("Custom") == "Custom Extension"
    assert v.get_predicate() == "VendorXSource"
    assert v.get_predicate(with_has=True) == "HasVendorXSource"
    assert v.get_decoder_namespace() is None
    assert v.get_decoder_namespace("Custom") == "Custom"
    for name in (
        "get_feature",
        "get_arch",
        "get_attr",
        "get_version",
        "get_description",
        "get_predicate",
        "get_decoder_namespace",
    ):
        assert getattr(v, name)() == getattr(v.materialize(), name)()
    assert v.riscv.xlen == 32
    assert m.settings.models["Demo"].extensions["Custom"].riscv.xlen is None
    assert "settings" not in s.__dict__  # No materialized extension settings attached.


def test_default_feature_and_missing_yaml_nodes():
    m = model()
    del m.settings.models["Demo"].extensions["Custom"]
    assert m.sets["Custom"].settings.feature == "XCustom"
    assert m.sets["Custom"].settings.get_arch() == "xcustom"
    assert m.sets["Custom"].settings.riscv is None
    m.settings.models.clear()
    assert m.sets["Custom"].settings.feature == "XCustom"


def test_live_nested_views_follow_subtree_replacement():
    m = model()
    v = m.sets["Custom"].settings
    riscv = v.riscv
    features = riscv.features
    overrides = v.passes.overrides
    old = m.settings.models["Demo"].extensions["Custom"]
    m.settings.models["Demo"].extensions["Custom"] = ExtensionsSettings(
        arch="xreplacement", riscv=RISCVSettings(xlen=64, features=["zbb"]), passes=deepcopy(old.passes)
    )
    assert v.arch == "xreplacement" and riscv.xlen == 64
    assert list(features) == ["zbb"]
    m.settings.models["Demo"].extensions["Custom"].passes.overrides["extract"]["enabled"] = True
    assert overrides["extract"]["enabled"] is True


@pytest.mark.parametrize(
    "mutation",
    [
        lambda v: setattr(v, "arch", "xother"),
        lambda v: setattr(v.riscv, "xlen", 64),
        lambda v: v.riscv.features.append("zbb"),
        lambda v: v.passes.overrides.__setitem__("other", {}),
        lambda v: v.passes.overrides["extract"].__setitem__("enabled", True),
        lambda v: v.passes.overrides["extract"]["arguments"].append(3),
    ],
)
def test_recursive_read_only_access(mutation):
    m = model()
    before = m.settings.to_yaml()
    with pytest.raises((AttributeError, TypeError)):
        mutation(m.sets["Custom"].settings)
    assert m.settings.to_yaml() == before


def test_explicit_snapshot_is_mutable_and_independent():
    m = model()
    v = m.sets["Custom"].settings
    snapshot = v.materialize()
    assert isinstance(snapshot, ExtensionsSettings)
    assert snapshot.riscv.xlen == 32
    snapshot.riscv.features.append("zbb")
    snapshot.passes.overrides["extract"]["arguments"].append(3)
    assert list(v.riscv.features) == ["m"]
    assert list(v.passes.overrides["extract"]["arguments"]) == [1, 2]
    merged = RISCVSettings().merge(materialize_settings(v.riscv))
    assert merged.features == ["m"] and merged.xlen == 32
    legacy = RISCVSettings(xlen=64)
    assert materialize_settings(legacy) is legacy


@pytest.mark.parametrize("copy_model", [lambda m: pickle.loads(pickle.dumps(m)), deepcopy])
def test_binding_survives_serialization_without_persisting_wrappers(copy_model):
    m = model()
    m.sets["Other"] = instruction_set("Other")
    m.sets["Other"].bind_settings_view(m.settings, "Demo")
    assert b"ExtensionSettingsView" not in pickle.dumps(m)
    restored = copy_model(m)
    s = restored.sets["Custom"]
    assert s.__dict__["_settings_view_binding"][0] is restored.settings
    assert restored.sets["Other"].__dict__["_settings_view_binding"][0] is restored.settings
    assert isinstance(s.settings, ExtensionSettingsView)
    restored.settings.models["Demo"].extensions["Custom"].arch = "xrestored"
    assert s.settings.arch == "xrestored"
    assert m.sets["Custom"].settings.arch == "xcustom"


def test_old_pickle_layout_and_explicit_rebinding():
    m = model()
    s = m.sets["Custom"]
    legacy = ExtensionsSettings(arch="xlegacy")
    s.settings = legacy
    assert s.__dict__["settings"] is legacy
    assert "_settings_view_binding" not in s.__dict__
    assert pickle.loads(pickle.dumps(s)).settings.arch == "xlegacy"
    s.bind_settings_view(m.settings, "Demo")
    assert s.settings.arch == "xcustom"


def test_scope_and_attribute_changes_are_not_cached():
    m = model()
    s = m.sets["Custom"]
    view = s.settings
    s.attributes[SA.FEATURE] = "XLive"
    assert view.feature == "XLive"
    m.settings.models["Other"] = deepcopy(m.settings.models["Demo"])
    m.settings.models["Other"].extensions["Custom"].arch = "xother"
    other = instruction_set()
    other.bind_settings_view(m.settings, "Other")
    assert other.settings.arch == "xother" and s.settings.arch == "xcustom"


@pytest.mark.parametrize("attributes", [{SA.EXPERIMENTAL: "bad"}, {SA.VER: "1.0", SA.VERSION: "2.0"}])
def test_source_annotation_validation_preserved(attributes):
    with pytest.raises(ValueError):
        settings_from_attributes(instruction_set(attributes=attributes))


def test_transient_wrappers_cannot_be_serialized_directly():
    v = model().sets["Custom"].settings
    for wrapper in (v, v.riscv, v.riscv.features, v.passes.overrides):
        with pytest.raises(TypeError, match="transient"):
            pickle.dumps(wrapper)


def test_cli_mode_persistence_and_identical_tablegen(tmp_path):
    def run(module, *args):
        p = subprocess.run([sys.executable, "-m", module, *map(str, args)], text=True, capture_output=True)
        assert p.returncode == 0, p.stdout + p.stderr

    fixture = ROOT / "tests/fixtures/array_normalization.core_desc"
    run("seal5.frontends.coredsl", fixture, "-o", tmp_path)
    path = tmp_path / "array_normalization.seal5model"
    run("seal5.transform.converter", tmp_path / "array_normalization.m2isarmodel")
    for module in (
        "collect_register_operands.collect",
        "collect_immediate_operands.collect",
        "collect_operand_types.collect",
        "detect_inouts.collect",
    ):
        run("seal5.transform." + module, path)
    config = tmp_path / "settings.yml"
    config.write_text(
        "models:\n  array_normalization:\n    extensions:\n      ArrayNormalization:\n"
        "        arch: xarray\n        vendor: true\n        riscv:\n          features: [m]\n"
    )
    run("seal5.transform.process_settings.transform", path, "--yaml", config)
    eager = load_model(path).sets["ArrayNormalization"].settings
    eager_output = tmp_path / "eager"
    eager_output.mkdir()
    run("seal5.backends.riscv_instr_info.writer", path, "-o", eager_output, "--splitted", "--no-add-intrinsics")
    run("seal5.transform.process_settings.transform", path, "--yaml", config, "--views")
    restored = load_model(path)
    view = restored.sets["ArrayNormalization"].settings
    assert isinstance(view, ExtensionSettingsView) and view.materialize() == eager
    run("seal5.transform.process_settings.transform", path, "--yaml", config)
    assert isinstance(load_model(path).sets["ArrayNormalization"].settings, ExtensionSettingsView)
    lazy_output = tmp_path / "views"
    lazy_output.mkdir()
    run("seal5.backends.riscv_instr_info.writer", path, "-o", lazy_output, "--splitted", "--no-add-intrinsics")
    for old in eager_output.rglob("*.td"):
        assert old.read_bytes() == (lazy_output / old.relative_to(eager_output)).read_bytes()
    run("seal5.transform.process_settings.transform", path, "--yaml", config, "--no-views")
    assert isinstance(load_model(path).sets["ArrayNormalization"].settings, ExtensionsSettings)
