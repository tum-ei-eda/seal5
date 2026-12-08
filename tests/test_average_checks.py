# SPDX-License-Identifier: Apache-2.0
import unittest
from seal5.tools.average_checks import average_spec, check_selection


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

    def test_immediate_forms_are_not_runtime_register_tests(self):
        self.assertIsNone(average_spec("SEAL5_CV_AVG_SCI_H"))
