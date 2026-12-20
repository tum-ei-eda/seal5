# SPDX-License-Identifier: Apache-2.0
"""The full CoreV demo must not silently drop extensions or orphan intrinsics."""

from pathlib import Path
import re
import runpy
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from seal5.settings import PatchSettings, Seal5Settings

import yaml

ROOT = Path(__file__).resolve().parents[1] / "examples" / "corev"


class CoreVConfigurationTests(unittest.TestCase):
    def test_model_settings_have_one_owner(self):
        shared = yaml.safe_load((ROOT / "cfg/corev.yml").read_text())
        self.assertNotIn("models", shared)
        owners = {}
        for config in (ROOT / "cfg").glob("*.yml"):
            data = yaml.safe_load(config.read_text())
            for model in data.get("models", {}):
                self.assertEqual(config.stem, model)
                self.assertNotIn(model, owners)
                owners[model] = config.name
        self.assertEqual(len(owners), 6)

    def test_intrinsics_reference_real_instructions(self):
        for config in sorted((ROOT / "cfg").glob("XCoreV*.yml")):
            source = ROOT / "cdsl" / f"{config.stem}.core_desc"
            instructions = set(re.findall(r"^\s*(CV_\w+)\s*(?:\[\[.*?\]\]\s*)*\{", source.read_text(), re.MULTILINE))
            data = yaml.safe_load(config.read_text())
            for intrinsic in data.get("intrinsics", {}).get("intrinsics", []):
                with self.subTest(config=config.name, intrinsic=intrinsic["instr_name"]):
                    self.assertEqual(intrinsic["set_name"], config.stem)
                    self.assertIn(intrinsic["instr_name"].removeprefix("SEAL5_"), instructions)
                    name = intrinsic["instr_name"].removeprefix("SEAL5_")
                    block = re.search(
                        r"^\s*" + name + r"\s*(?:\[\[.*?\]\]\s*)*\{(.*?)(?=^\s*CV_\w+\s*(?:\[\[.*?\]\]\s*)*\{|\Z)",
                        source.read_text(),
                        re.MULTILINE | re.DOTALL,
                    ).group(1)
                    encoding = re.search(r"encoding:\s*(.*?);", block, re.DOTALL).group(1)
                    fields = set(re.findall(r"(\w+)\[", encoding))
                    arguments = [argument["arg_name"] for argument in intrinsic["args"]]
                    self.assertEqual(len(arguments), len(set(arguments)))
                    self.assertEqual(intrinsic["ret_type"], "i32")
                    for argument in intrinsic["args"]:
                        self.assertIn(argument["arg_name"], fields)
                        if argument["arg_name"] not in {"rd", "rs1", "rs2", "rs3"}:
                            self.assertTrue(argument.get("immediate"), argument)

    def test_filters_keep_all_corev_instructions(self):
        data = yaml.safe_load((ROOT / "cfg/filter.yml").read_text())["filter"]
        self.assertEqual(data["instructions"]["drop"], [])
        self.assertIn("RV32I", data["sets"]["drop"])
        self.assertIn("RV64I", data["sets"]["drop"])

    def test_capability_patch_skips_updated_dependencies(self):
        data = yaml.safe_load((ROOT / "cfg/corev.yml").read_text())
        patch = PatchSettings(**next(p for p in data["patches"] if p["name"] == "corev_packed_capabilities"))
        with TemporaryDirectory() as directory:
            deps = Path(directory)
            features = deps / "cdsl2llvm/llvm/lib/Target/RISCV/RISCVFeatures.td"
            features.parent.mkdir(parents=True)
            settings = SimpleNamespace(deps_dir=deps)
            features.write_text("def FeatureGPR32V;\n")
            self.assertTrue(patch.check_enabled(settings))
            features.write_text("def FeatureGPR32V;\ndef FeatureGPR32VAdd;\n")
            self.assertFalse(patch.check_enabled(settings))

    def test_dynamic_slice_fix_is_owned_by_pattern_gen_integration(self):
        # PatternGen integration repairs the copied parser before CORE-V patches.
        # A guard inspecting the raw dependency would select the repair twice.
        data = yaml.safe_load((ROOT / "cfg/corev.yml").read_text())
        self.assertNotIn("corev_dynamic_slice_bounds", [p["name"] for p in data["patches"]])
        self.assertNotIn("../patches/llvm22-dynamic-slice-bounds.patch", [p["file"] for p in data["patches"]])

    def test_fixed_vector_splat_compatibility_skips_imported_verifier(self):
        data = yaml.safe_load((ROOT / "cfg/corev.yml").read_text())
        entry = next(p for p in data["patches"] if p["name"] == "corev_fixed_vector_splats")
        compatibility = PatchSettings(**entry)
        with TemporaryDirectory() as folder:
            deps = Path(folder)
            settings = SimpleNamespace(deps_dir=deps)
            verifier = deps / "cdsl2llvm/llvm/lib/CodeGen/MachineVerifier.cpp"
            verifier.parent.mkdir(parents=True)
            verifier.write_text("Destination type must be a scalable vector")
            self.assertTrue(compatibility.check_enabled(settings))
            verifier.write_text("Destination type must be a vector")
            self.assertFalse(compatibility.check_enabled(settings))

    def test_feature_capacity_patch_preserves_larger_target_bitsets(self):
        data = yaml.safe_load((ROOT / "cfg/llvm23.yml").read_text())
        entry = next(p for p in data["patches"] if p["name"] == "corev_subtarget_feature_capacity")
        capacity_patch = PatchSettings(**entry)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            settings = Seal5Settings(directory=str(root / "source"), meta_dir=str(root / "metadata"))
            header = settings.source_dir / "llvm/include/llvm/TargetParser/SubtargetFeature.h"
            dependency_header = settings.deps_dir / "cdsl2llvm/llvm/include/llvm/TargetParser/SubtargetFeature.h"
            header.parent.mkdir(parents=True)
            dependency_header.parent.mkdir(parents=True)
            for words, dependency_words in ((6, 7), (7, 6), (8, 6)):
                header.write_text(f"const unsigned MAX_SUBTARGET_WORDS = {words};\n")
                dependency_header.write_text(f"const unsigned MAX_SUBTARGET_WORDS = {dependency_words};\n")
                self.assertEqual(capacity_patch.check_enabled(settings), words == 6)

    def test_shared_config_preserves_branch_memory_and_arithmetic(self):
        data = yaml.safe_load((ROOT / "cfg/corev.yml").read_text())
        check = data["passes"]["overrides"]["check_pattern_support"]
        self.assertTrue(check["allow_memory"])
        self.assertTrue(check["allow_branches"])
        for name in ("behav_to_llvmir", "behav_to_pat"):
            self.assertFalse(data["passes"]["overrides"][name]["no_extend"])

    def test_supported_versions_load_shared_settings_and_same_tests(self):
        from seal5 import wrapper

        inventories = []
        for major, release in ((21, "21.1.7"), (22, "22.1.8"), (23, "23.1.3")):
            with self.subTest(major=major):
                with (
                    patch.object(wrapper, "LLVM_REF", f"llvmorg-{release}"),
                    patch.object(wrapper, "run_seal5_flow") as run,
                ):
                    runpy.run_path(str(ROOT.parent / "corev_demo.py"))
                files = run.call_args.args[0]
                self.assertIn(ROOT / "cfg/corev.yml", files)
                self.assertIn(ROOT / "cfg/XCoreVMem.yml", files)
                overlay = ROOT / "cfg" / f"llvm{major}.yml"
                self.assertIn(overlay, files)
                data = yaml.safe_load(overlay.read_text())
                self.assertEqual(
                    data["tools"]["pattern_gen"]["ref"],
                    f"llvm-{release}-seal5-" + {21: "20261216", 22: "20261213", 23: "20261214"}[major],
                )
                for entry in data["patches"]:
                    self.assertTrue((overlay.parent / entry["file"]).is_file(), entry)
                tests = set(wrapper.group_files(files)[2])
                self.assertIn(ROOT / "tests/simd/*.c", tests)
                self.assertIn(ROOT / "tests/compat/*.ll", tests)
                # Seal5 stages all test inputs in one directory by basename.
                staged = {}
                for pattern in sorted(tests):
                    for source in pattern.parent.glob(pattern.name):
                        previous = staged.setdefault(source.name, source)
                        self.assertEqual(previous, source, f"Test filename collision: {previous} and {source}")
                for group in ("alu", "mac"):
                    self.assertIn(f"cv-{group}-aliases.test-mc.s", staged)
                llvm22_tests = {p for p in tests if p.parent == ROOT / "tests/llvm22"}
                expected = (
                    {
                        ROOT / "tests/llvm22" / name
                        for name in (
                            "packed-extract.ll",
                            "packed-deinterleave.ll",
                            "live-upper-insert.ll",
                            "gather-profitability.c",
                            "cv32e40p-speed-tuning.c",
                        )
                    }
                    if major == 22
                    else set()
                )
                self.assertEqual(llvm22_tests, expected)
                inventories.append(tests - llvm22_tests)
        for inventory in inventories[1:]:
            self.assertEqual(inventories[0], inventory)

    def test_llvm21_uses_adapted_compatibility_patch_only(self):
        shared = yaml.safe_load((ROOT / "cfg/corev.yml").read_text())
        names = {"corev_fp_vector_legalization", "corev_rv32d_gtrunc", "corev_register_offset_asm"}
        entries = [PatchSettings(**entry) for entry in shared["patches"] if entry["name"] in names]
        self.assertEqual(len(entries), 3)
        for major in (21, 22, 23):
            settings = SimpleNamespace(
                llvm=SimpleNamespace(state=SimpleNamespace(version=SimpleNamespace(major=major)))
            )
            for entry in entries:
                self.assertEqual(entry.check_enabled(settings), major != 21)
        overlay = yaml.safe_load((ROOT / "cfg/llvm21.yml").read_text())
        self.assertEqual([entry["name"] for entry in overlay["patches"]], ["corev_llvm21_compat"])

    def test_post_increment_memory_uses_native_configuration(self):
        data = yaml.safe_load((ROOT / "cfg/XCoreVMem.yml").read_text())
        rules = data["models"]["XCoreVMem"]["riscv"]["post_increment_memory"]
        self.assertEqual(len(rules), 16)
        self.assertEqual({r["offset_kind"] for r in rules}, {"simm12", "register"})
        self.assertTrue((ROOT / "tests/compat/post-increment-memory.ll").is_file())

    def test_older_versions_do_not_load_llvm22_23_compatibility_tests(self):
        from seal5 import wrapper

        with (
            patch.object(wrapper, "LLVM_REF", "llvmorg-20.1.0"),
            patch.object(wrapper, "run_seal5_flow") as run,
        ):
            runpy.run_path(str(ROOT.parent / "corev_demo.py"))
        self.assertNotIn(ROOT / "tests/compat/*.ll", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
