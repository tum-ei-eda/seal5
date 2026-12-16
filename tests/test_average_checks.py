# SPDX-License-Identifier: Apache-2.0
"""Check signed and unsigned average instruction selection and writeback."""

import unittest
from seal5.tools.average_checks import average_spec, bitwise_spec, check_selection, execute


class AverageSelectionTests(unittest.TestCase):
    def asm(self, op="avg.h", tail="sw a3, 0(a0)\n ret"):
        return f"implSEAL5_CV_AVG_H:\n seal5.cv.{op} a3, a1, a2\n {tail}\n.Lfunc_end0:\n"

    def test_correct_average_instruction(self):
        self.assertEqual(check_selection(self.asm(), average_spec("SEAL5_CV_AVG_H")), 177)

    def test_unsigned_average_is_not_a_signed_alias(self):
        with self.assertRaises(ValueError):
            check_selection(self.asm("avgu.h"), average_spec("SEAL5_CV_AVG_H"))

    def test_wrong_store_and_unknown_instruction_fail(self):
        for tail in ("sw a3, 4(a0)\n ret", "sw a1, 0(a0)\n ret", "mul a3, a1, a2\n sw a3, 0(a0)\n ret"):
            with self.assertRaises(ValueError):
                check_selection(self.asm(tail=tail), average_spec("SEAL5_CV_AVG_H"))

    def test_full_word_add_shift_is_not_a_lane_average(self):
        asm = "implSEAL5_CV_AVG_H:\n add a3, a1, a2\n srai a3, a3, 1\n sw a3, 0(a0)\n ret\n"
        with self.assertRaises(ValueError):
            check_selection(asm, average_spec("SEAL5_CV_AVG_H"))

    def test_custom_bitwise_in_average_lowering(self):
        for op in ("or", "and"):
            for width in ("b", "h"):
                assembly = self.asm(tail=f"seal5.cv.{op}.{width} a3, a3, a3\n sw a3, 0(a0)\n ret")
                self.assertEqual(check_selection(assembly, average_spec("SEAL5_CV_AVG_H")), 177)

    def test_bitwise_width_aliases_and_wrong_operations(self):
        for op in ("and", "or", "xor"):
            spec = bitwise_spec("SEAL5_CV_" + op.upper() + "_H")
            for selected in (op, "seal5.cv." + op + ".b", "seal5.cv." + op + ".h"):
                assembly = f"{spec['function']}:\n {selected} a3, a1, a2\n sw a3, 0(a0)\n ret\n"
                self.assertEqual(check_selection(assembly, spec), 177)
            wrong = "xor" if op != "xor" else "or"
            with self.assertRaises(ValueError):
                check_selection(assembly.replace("cv." + op, "cv." + wrong), spec)
            with self.assertRaises(ValueError):
                check_selection(assembly.replace("0(a0)", "4(a0)"), spec)
        self.assertIsNone(bitwise_spec("SEAL5_CV_OR_SC_H"))
        with self.assertRaises(ValueError):
            execute([("seal5.cv.or.sc.b", ["a3", "a1", "a2"])], 1, 2)

    def test_immediate_forms_are_not_runtime_register_tests(self):
        self.assertIsNone(average_spec("SEAL5_CV_AVG_SCI_H"))
