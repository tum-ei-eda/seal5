# SPDX-License-Identifier: Apache-2.0
"""Import packed support completely while retaining the legacy scalar path."""

from pathlib import Path
import tempfile
import difflib
import subprocess
import unittest

from seal5.tools.cdsl2llvm import get_pattern_gen_backend_patch


class PackedSIMDImportTests(unittest.TestCase):
    def materialize(self, root, packed):
        source, native = root / "source", root / "native"
        target = Path("llvm/lib/Target/RISCV")
        files = [
            "GISel/RISCVInstructionSelector.cpp",
            "RISCVInstrInfo.cpp",
            "RISCVLateBranchOpt.cpp",
            "RISCVRedundantCopyElimination.cpp",
            "GISel/RISCVLegalizerInfo.cpp",
            "RISCVInstrInfo.td",
            "RISCVISelLowering.cpp",
            "RISCVISelDAGToDAG.cpp",
            "RISCVTargetTransformInfo.cpp",
            "RISCVTargetTransformInfo.h",
            "RISCVRegisterInfo.cpp",
            "GISel/RISCVRegisterBankInfo.cpp",
            "GISel/RISCVRegisterBanks.td",
            "Disassembler/RISCVDisassembler.cpp",
            "RISCVRegisterInfo.td",
            "RISCVFeatures.td",
        ]
        for name in files:
            for tree, text in ((source, "SOURCE_SUPPORT\n"), (native, "NATIVE_SUPPORT\n")):
                path = tree / target / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        (native / target / "RISCVRegisterInfo.td").write_text(
            "NATIVE_SUPPORT\nlet RegInfos = XLenRI in {\n  NATIVE_REGISTER_TAIL\n}\n"
        )
        (native / target / "RISCVFeatures.td").write_text(
            'NATIVE_SUPPORT\ndef FeatureStdExtSvinval : RISCVExtension<1, 0, "Page-Based Memory Types">;\n'
            "NATIVE_FEATURE_TAIL\nNATIVE_FEATURE_TAIL2\nNATIVE_FEATURE_TAIL3\n\n"
        )
        (native / target / "GISel/RISCVLegalizerInfo.cpp").write_text(
            "NATIVE_LEGALIZER\n  case Intrinsic::riscv_vsetvli:\n"
        )
        (source / target / "RISCVInstrInfo.td").write_text(
            'include "/tmp/validation-only.td"\n'
            "def patterngen_btarget : Operand {\n}\n"
            "// PATTERNGEN_GPR32V_BRIDGES_BEGIN\nPACKED_BRIDGE\n// PATTERNGEN_GPR32V_BRIDGES_END\n"
        )
        if packed:
            (source / target / "RISCVRegisterInfo.td").write_text(
                'def GPR32V2 : RegisterClass<"RISCV", [v2i16], 32, (add X0)> {\n}\n'
                'def GPR32V4 : RegisterClass<"RISCV", [v4i8], 32, (add X0)> {\n}\n'
            )
            (source / target / "RISCVFeatures.td").write_text(
                'def FeatureGPR32V : SubtargetFeature<"gpr32v", "HasGPR32V", "true", "Packed">;\n'
                'def HasGPR32V : Predicate<"Subtarget->hasGPR32V()">;\n\n'
                'def FeatureGPR32VAdd : SubtargetFeature<"gpr32v-add", "HasGPR32VAdd", "true", "Add">;\n\n'
                'def FeatureGPR32VSub : SubtargetFeature<"gpr32v-sub", "HasGPR32VSub", "true", "Sub">;\n\n'
                'def FeatureGPR32VCmp : SubtargetFeature<"gpr32v-cmp", "HasGPR32VCmp", "true", "Cmp">;\n\n'
            )
        patch = get_pattern_gen_backend_patch(source, native, root)
        return Path(patch.file).read_text()

    def test_backend_import_preserves_llvm_backports_and_rejects_conflicts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.materialize(root, True)
            source, native = root / "source", root / "native"
            path = Path("llvm/lib/Target/RISCV/RISCVISelDAGToDAG.cpp")
            base = "header\nfirst\nsecond\nthird\ngetTargetConstant(value)\n"
            backport = base.replace("getTargetConstant", "getSignedTargetConstant")

            def git(*args):
                command = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *args]
                subprocess.run(command, cwd=native, check=True)

            (native / path).write_text(base)
            git("init", "-q")
            git("add", ".")
            git("commit", "-qm", "release")
            git("tag", "llvmorg-22.1.8")
            (native / path).write_text(backport)
            git("commit", "-qam", "backport")
            (source / path).write_text("PATTERNGEN\n" + base)
            patch = get_pattern_gen_backend_patch(source, native, root)
            git("apply", patch.file)
            self.assertEqual((native / path).read_text(), "PATTERNGEN\n" + backport)

            git("restore", ".")
            (source / path).write_text(base.replace("getTargetConstant", "conflictingChange"))
            with self.assertRaisesRegex(RuntimeError, r"conflicts.*RISCVISelDAGToDAG.cpp"):
                get_pattern_gen_backend_patch(source, native, root)

    def test_imports_indexed_tablegen_variant_search(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.materialize(root, True)
            path = Path("llvm/utils/TableGen/Common/CodeGenDAGPatterns.cpp")
            for tree, text in (("source", "variantShapeHash\nINDEXED_SEARCH\n"), ("native", "LINEAR_SEARCH\n")):
                dest = root / tree / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(text)
            patch = get_pattern_gen_backend_patch(root / "source", root / "native", root)
            text = Path(patch.file).read_text()
            self.assertIn(str(path), text)
            self.assertIn("+INDEXED_SEARCH", text)
            self.assertIn("-LINEAR_SEARCH", text)

    def test_updated_backend_imports_capabilities_lane_combiner_and_verifier(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.materialize(root, True)
            paths = (
                "llvm/include/llvm/Target/GlobalISel/Combine.td",
                "llvm/lib/CodeGen/MachineVerifier.cpp",
                "llvm/lib/Target/RISCV/GISel/RISCVPostLegalizerCombiner.cpp",
                "llvm/lib/Target/RISCV/RISCVCombine.td",
            )
            for path in paths:
                for tree, text in (("source", "UPDATED_SUPPORT\n"), ("native", "OLD_SUPPORT\n")):
                    dest = root / tree / path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(text)
            features = root / "source/llvm/lib/Target/RISCV/RISCVFeatures.td"
            features.write_text(
                features.read_text()
                + 'def FeatureSeal5Rotate32 : SubtargetFeature<"rotate", "Rotate", "true", "Rotate">;\n'
                'def FeatureSeal5MinMax32 : SubtargetFeature<"minmax", "MinMax", "true", "MinMax">;\n'
            )
            patch = get_pattern_gen_backend_patch(root / "source", root / "native", root)
            contents = Path(patch.file).read_text()
            for path in paths:
                self.assertIn("b/" + path, contents)
            for feature in ("FeatureSeal5Rotate32", "FeatureSeal5MinMax32"):
                self.assertIn("+def " + feature, contents)

    def test_packed_import_contains_all_support(self):
        with tempfile.TemporaryDirectory() as folder:
            patch = self.materialize(Path(folder), True)
            for name in (
                "RISCVRegisterInfo.td",
                "RISCVFeatures.td",
                "RISCVISelLowering.cpp",
                "RISCVISelDAGToDAG.cpp",
                "GISel/RISCVRegisterBanks.td",
                "GISel/RISCVRegisterBankInfo.cpp",
            ):
                self.assertIn("b/llvm/lib/Target/RISCV/" + name, patch)
            self.assertIn("+def GPR32V2", patch)
            self.assertIn("+def GPR32V4", patch)
            self.assertIn("+def FeatureGPR32V", patch)
            self.assertIn("+PACKED_BRIDGE", patch)
            self.assertNotIn("validation-only", patch)
            self.assertIn("+SOURCE_SUPPORT", patch)

    def test_backend_import_preserves_marker_patch_context(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.materialize(root, True)
            native = root / "native"
            target = Path("llvm/lib/Target/RISCV")
            marker_diff = []
            for name in ("RISCVFeatures.td", "RISCVRegisterInfo.td"):
                path = target / name
                original = (native / path).read_text()
                # The LLVM 22 feature marker patch removes the last blank line;
                # the register marker patch adds its site at the end of file.
                updated = original[:-1] if name == "RISCVFeatures.td" else original + "\n// INSERTION_START\n"
                marker_diff.extend(
                    difflib.unified_diff(
                        original.splitlines(keepends=True),
                        updated.splitlines(keepends=True),
                        fromfile=f"a/{path}",
                        tofile=f"b/{path}",
                    )
                )
            marker_patch = root / "markers.patch"
            marker_patch.write_text("".join(marker_diff))
            for patch in (root / "pattern_gen_backend_support.patch", marker_patch):
                subprocess.run(["git", "apply", str(patch)], cwd=native, check=True, capture_output=True)
            self.assertIn("def GPR32V2", (native / target / "RISCVRegisterInfo.td").read_text())
            self.assertTrue((native / target / "RISCVRegisterInfo.td").read_text().endswith("// INSERTION_START\n"))
            self.assertIn("def FeatureGPR32V", (native / target / "RISCVFeatures.td").read_text())

    def test_capabilities_precede_generated_extension_site(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.materialize(root, True)
            native = root / "native"
            subprocess.run(
                ["git", "apply", str(root / "pattern_gen_backend_support.patch")],
                cwd=native,
                check=True,
                capture_output=True,
            )
            text = (native / "llvm/lib/Target/RISCV/RISCVFeatures.td").read_text()
            site = text.index("def FeatureStdExtSvinval")
            for name in ("FeatureGPR32V", "HasGPR32V", "FeatureGPR32VAdd", "FeatureGPR32VSub", "FeatureGPR32VCmp"):
                self.assertLess(text.index("def " + name + " "), site)

    def test_packed_legalizer_marker_whitespace(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.materialize(root, True)
            target = Path("llvm/lib/Target/RISCV/GISel/RISCVLegalizerInfo.cpp")
            content = (
                "  const LLT nxv8p0 = LLT::scalable_vector(8, p0);\n"
                "  const LLT nxv16p0 = LLT::scalable_vector(16, p0);\n\n"
                "  using namespace TargetOpcode;\n\n"
                "  auto BoolVecTys = {};\n"
            )
            (root / "native" / target).write_text(content)
            (root / "source" / target).write_text(content.replace("\n\n", "\n\n\n"))
            patch = get_pattern_gen_backend_patch(root / "source", root / "native", root)
            # Only whitespace at marker sites differs, so no legalizer diff remains.
            self.assertNotIn("b/" + str(target), Path(patch.file).read_text())

    def test_legacy_keeps_native_legalizer(self):
        with tempfile.TemporaryDirectory() as folder:
            patch = self.materialize(Path(folder), False)
            self.assertIn("NATIVE_LEGALIZER", patch)
            self.assertIn("+  case Intrinsic::riscv_pg_branch:", patch)
            self.assertNotIn("b/llvm/lib/Target/RISCV/RISCVRegisterInfo.td", patch)
            self.assertNotIn("PACKED_BRIDGE", patch)


if __name__ == "__main__":
    unittest.main()
