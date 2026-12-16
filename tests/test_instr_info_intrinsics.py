# SPDX-License-Identifier: Apache-2.0
"""Instruction metadata is independent of intrinsic pattern generation."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from seal5.backends.riscv_instr_info import writer
from seal5.model import Seal5InstrAttribute as Attr
from seal5.settings import ExtensionsSettings, IntrinsicDefn, IntrinsicsSettings, Seal5Settings


class InstructionInfoTests(unittest.TestCase):
    def write_instruction(self, settings, *options):
        instr = SimpleNamespace(name="MAC", mnemonic="mac", attributes={Attr.USES: ["FRM"], Attr.DEFS: ["State"]})
        extension = SimpleNamespace(xlen=32, settings=ExtensionsSettings(predicate="Test"), instructions={"MAC": instr})
        model = SimpleNamespace(settings=settings, sets={"Test": extension})
        with tempfile.TemporaryDirectory() as output:
            argv = ["writer", "test.seal5model", "-o", output, *options]
            with (
                patch("sys.argv", argv),
                patch.object(writer, "load_model", return_value=model),
                patch.object(writer, "gen_riscv_instr_info_str", return_value="def MAC;"),
            ):
                writer.main()
            filename = "Test/MACInstrInfo.td" if "--splitted" in options else "TestInstrInfo.td"
            self.assertIn("def MAC;", (Path(output) / filename).read_text())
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
