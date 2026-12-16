# SPDX-License-Identifier: Apache-2.0
"""Check CORE-V average lane widths, overflow, and shift signedness."""

import importlib.util
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1] / "examples/corev"
SPEC = importlib.util.spec_from_file_location("average_semantics", ROOT / "check_simd_average_semantics.py")
AVERAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AVERAGE)


class AverageSemanticsTests(unittest.TestCase):
    def test_lane_overflow_and_shift_signedness(self):
        for bits in (8, 16):
            with self.subTest(bits=bits):

                def replicate(v):
                    return sum(v << (lane * bits) for lane in range(32 // bits))

                a = replicate(1 << (bits - 2))
                self.assertEqual(AVERAGE.reference(a, a, bits, True, "VV"), replicate(3 << (bits - 2)))
                self.assertEqual(AVERAGE.reference(a, a, bits, False, "VV"), a)
                minimum = replicate(1 << (bits - 1))
                self.assertEqual(AVERAGE.reference(minimum, minimum, bits, True, "VV"), 0)
                self.assertEqual(AVERAGE.reference(minimum, minimum, bits, False, "VV"), 0)
                self.assertEqual(AVERAGE.reference(0, -1, bits, True, "SCI"), 0xFFFFFFFF)
                self.assertEqual(AVERAGE.reference(0, 63, bits, False, "SCI"), replicate(31))

    def test_all_average_forms_use_explicit_lane_width_and_one_output(self):
        source = ROOT / "cdsl/XCoreVSimd.core_desc"
        if not source.is_file():
            self.skipTest("CORE-V CoreDSL submodule is not initialized")
        blocks = list(
            re.finditer(
                r"(?m)^        (CV_AVG(U?)_(?:SC_|SCI_)?([BH])) \{.*?(?=^        CV_|\Z)", source.read_text(), re.S
            )
        )
        self.assertEqual(len(blocks), 12)
        for match in blocks:
            signed = "unsigned" if match[2] else "signed"
            bits = 8 if match[3] == "B" else 16
            with self.subTest(instruction=match[1]):
                self.assertEqual(
                    len(re.findall(rf"unsigned<{bits}> lane\d+ = \(\({signed}<{bits}>", match.group())), 32 // bits
                )
                self.assertEqual(len(re.findall(r"X\[rd\]\s*=", match.group())), 1)
                self.assertNotRegex(match.group(), r"X\[rd\]\[")
