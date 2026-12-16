# SPDX-License-Identifier: Apache-2.0
"""Instruction metadata is independent of intrinsic pattern generation."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import yaml

from seal5.backends.riscv_instr_info import writer
from seal5.model import Seal5InstrAttribute as Attr
from seal5.settings import ExtensionsSettings, IntrinsicArg, IntrinsicDefn, IntrinsicsSettings, Seal5Settings


class InstructionInfoTests(unittest.TestCase):
    def test_gisel_legalizes_only_matching_xlen_register_signatures(self):
        ext = ExtensionsSettings(arch="xmath", feature="XMath", vendor=True)
        instr = SimpleNamespace(llvm_writes=["GPR:$rd"], llvm_intrin_reads=["GPR:$rs1"])
        for width in (32, 64):
            ty = f"i{width}"
            intrinsic = IntrinsicDefn("FOO", "foo", ret_type=ty, args=[IntrinsicArg("rs1", ty)])

            def emit():
                return writer.gisel_intrinsic_case(instr, intrinsic, "Math", ext, width)

            self.assertEqual(
                emit(), f"  case Intrinsic::riscv_xmath_foo:\n    return XLen == {width} && STI.hasVendorXMath();"
            )
            intrinsic.args[0].immediate = True
            self.assertIsNone(emit())
            intrinsic.args[0] = IntrinsicArg("rs1", "i8")
            self.assertIsNone(emit())
            intrinsic.args[0] = IntrinsicArg("rs1", ty)
            intrinsic.ret_type = "i16"
            self.assertIsNone(emit())
            intrinsic.ret_type = ty
            instr.llvm_writes = ["GPRPair:$rd"]
            self.assertIsNone(emit())
            instr.llvm_writes = ["GPR:$rd"]

    def test_gisel_cases_follow_emitted_patterns(self):
        intrinsic = IntrinsicDefn("mac", "read", set_name="Test", ret_type="i32", args=[], has_side_effects=True)
        settings = Seal5Settings(intrinsics=IntrinsicsSettings([intrinsic]))
        for major in (20, 21, 22, 23):
            settings.llvm = SimpleNamespace(state=SimpleNamespace(version=SimpleNamespace(major=major)))
            for enabled in (True, False):
                with self.subTest(major=major, enabled=enabled):
                    options = [] if enabled else ["--no-add-intrinsics"]
                    artifacts = self.write_instruction(settings, *options, index=True)
                    cases = [item for item in artifacts if item.get("key") == "riscv_legal_intrinsics"]
                    if enabled and major >= 21:
                        self.assertEqual(len(cases), 1)
                        self.assertIn("case Intrinsic::riscv_xtest_read:", cases[0]["content"])
                        self.assertIn("XLen == 32 && STI.hasTest()", cases[0]["content"])
                    else:
                        self.assertEqual(cases, [])

    def write_instruction(self, settings, *options, index=False):
        instr = SimpleNamespace(name="MAC", mnemonic="mac", attributes={Attr.USES: ["FRM"], Attr.DEFS: ["State"]})
        instr.llvm_writes = ["GPR:$rd"]
        instr.llvm_intrin_reads = []
        instr.llvm_intrin_ins_str = ""
        extension = SimpleNamespace(xlen=32, settings=ExtensionsSettings(predicate="Test"), instructions={"MAC": instr})
        model = SimpleNamespace(settings=settings, sets={"Test": extension})
        with tempfile.TemporaryDirectory() as output:
            argv = ["writer", "test.seal5model", "-o", output, *options]
            if index:
                argv.extend(["--index", str(Path(output) / "index.yml")])
            with (
                patch("sys.argv", argv),
                patch.object(writer, "load_model", return_value=model),
                patch.object(writer, "gen_riscv_instr_info_str", return_value="def MAC;"),
            ):
                writer.main()
            filename = "Test/MACInstrInfo.td" if "--splitted" in options else "TestInstrInfo.td"
            self.assertIn("def MAC;", (Path(output) / filename).read_text())
            if index:
                return yaml.safe_load((Path(output) / "index.yml").read_text())["artifacts"]
        return instr.attributes

    def test_optional_intrinsics(self):
        for settings in (None, Seal5Settings(), Seal5Settings(intrinsics=IntrinsicsSettings())):
            for options in ([], ["--no-add-intrinsics"], ["--splitted"], ["--splitted", "--no-add-intrinsics"]):
                with self.subTest(settings=settings, options=options):
                    self.assertNotIn(Attr.HAS_SIDE_EFFECTS, self.write_instruction(settings, *options))

    def test_state_metadata_preserves_existing_registers_without_patterns(self):
        intrinsic = IntrinsicDefn("mac", "mac", set_name="Test", has_side_effects=True, state_register="State")
        settings = Seal5Settings(intrinsics=IntrinsicsSettings([intrinsic]))
        attrs = self.write_instruction(settings, "--no-add-intrinsics")
        self.assertIn(Attr.HAS_SIDE_EFFECTS, attrs)
        self.assertEqual(attrs[Attr.USES], ["FRM", "State"])
        self.assertEqual(attrs[Attr.DEFS], ["State"])

        intrinsic.set_name = "Other"
        attrs = self.write_instruction(settings)
        self.assertNotIn(Attr.HAS_SIDE_EFFECTS, attrs)
        self.assertEqual(attrs[Attr.USES], ["FRM"])
