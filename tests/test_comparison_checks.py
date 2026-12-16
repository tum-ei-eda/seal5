# SPDX-License-Identifier: Apache-2.0
"""Verify packed comparison predicates and operand order."""

import unittest
from seal5.tools.comparison_checks import comparison_spec, check_selection


class ComparisonChecksTests(unittest.TestCase):
    def spec(self):
        return comparison_spec(
            "SEAL5_CV_CMPLT_H",
            "SEAL5_CV_CMPLT_H_",
            "seal5.cv.cmplt.h",
            "(ins GPR32V2:$rs1, GPR32V2:$rs2)",
            "%v = icmp slt <2 x i16> %a, %b\n%r = sext <2 x i1> %v to <2 x i16>",
        )

    def asm(self, op="cmplt", operands="a1, a2", store="sw a3, 0(a0)"):
        return f"implSEAL5_CV_CMPLT_H:\n seal5.cv.{op}.h a3, {operands}\n {store}\n ret\n.Lfunc_end0:\n"

    def mir(self, op="CMPLT", operands="%1, %2", store="SW %4, %0, 0"):
        return (
            "---\nname: implSEAL5_CV_CMPLT_H\nbody: |\n bb.0:\n"
            " %0:gpr = COPY $x10\n %1:gpr = COPY $x11\n %2:gpr = COPY $x12\n"
            f" %3:gpr32v2 = SEAL5_CV_{op}_H_ {operands}\n %4:gpr = COPY %3\n {store}\n...\n"
        )

    def test_direct_and_swapped_predicate_with_operand_order(self):
        for mode, contents in (
            ("asm", self.asm()),
            ("asm", self.asm("cmpgt", "a2, a1")),
            ("mir", self.mir()),
            ("mir", self.mir("CMPGT", "%2, %1")),
        ):
            check_selection(contents, self.spec(), mode)

    def test_wrong_predicate_order_and_writeback_fail(self):
        for mode, contents in (
            ("asm", self.asm("cmpgt")),
            ("asm", self.asm("cmpge", "a2, a1")),
            ("asm", self.asm(operands="a2, a1")),
            ("asm", self.asm(store="sw a1, 0(a0)")),
            ("asm", self.asm(store="sw a3, 4(a0)")),
            ("asm", self.asm(store="sw a3, 0(a1)")),
            ("mir", self.mir("CMPGT")),
            ("mir", self.mir(store="SW %1, %0, 0")),
            ("mir", self.mir(store="SW %4, %0, 4")),
        ):
            with self.subTest(mode=mode, contents=contents), self.assertRaises(ValueError):
                check_selection(contents, self.spec(), mode)

    def test_scalar_broadcast_and_average_forms_are_not_aliases(self):
        for name in ("SEAL5_CV_CMPLT_SC_H", "SEAL5_CV_CMPLT_SCI_H", "SEAL5_CV_AVG_H"):
            self.assertIsNone(comparison_spec(name, name + "_", "seal5.cv.cmplt.h", "", ""))

    def test_name_requires_matching_ir_predicate_and_full_mask(self):
        for ir in ("icmp sgt <2 x i16> %a, %b", "icmp slt <2 x i16> %a, %b\nzext <2 x i1> %v to <2 x i16>"):
            self.assertIsNone(
                comparison_spec(
                    "SEAL5_CV_CMPLT_H", "SEAL5_CV_CMPLT_H_", "seal5.cv.cmplt.h", "(ins GPR32V2:$rs1, GPR32V2:$rs2)", ir
                )
            )

    def test_all_ordered_predicates_have_the_correct_inverse_under_swap(self):
        from seal5.tools.comparison_checks import SWAPPED, PREDICATES
        import operator

        relations = {
            "eq": operator.eq,
            "ne": operator.ne,
            "slt": operator.lt,
            "sle": operator.le,
            "sgt": operator.gt,
            "sge": operator.ge,
            "ult": operator.lt,
            "ule": operator.le,
            "ugt": operator.gt,
            "uge": operator.ge,
        }
        for pred, swapped in SWAPPED.items():
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    self.assertEqual(relations[PREDICATES[pred]](a, b), relations[PREDICATES[swapped]](b, a))

    def test_generator_packages_standalone_checks_for_both_selectors(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        from seal5.tools.cdsl2llvm import run_pattern_gen

        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "bin").mkdir()
            (root / "bin/pattern-gen").touch()
            src = root / "source.core_desc"
            src.touch()
            dest = root / "SEAL5_CV_CMPLT_H.td"
            ir = (
                "define void @implSEAL5_CV_CMPLT_H(ptr %rd, i32 %rs1.seal5_value, i32 %rs2.seal5_value) {\n"
                "  %v = icmp slt <2 x i16> zeroinitializer, zeroinitializer\n"
                "  %r = sext <2 x i1> %v to <2 x i16>\n  ret void\n}\n"
            )
            dest.with_suffix(".ll").write_text(ir)

            def execute(*args, **kwargs):
                dest.write_text(
                    "def SEAL5_CV_CMPLT_H_ : RVInst_SEAL5_CV_CMPLT_H<(outs GPR32V2:$rd), "
                    "(ins GPR32V2:$rs1, GPR32V2:$rs2)>;\n"
                )
                return "Pattern for SEAL5_CV_CMPLT_H [seal5.cv.cmplt.h]: (setcc GPR32V2:$rs1, GPR32V2:$rs2, SETLT)\n"

            with (
                patch("seal5.tools.cdsl2llvm.utils.exec_getout", side_effect=execute),
                patch("seal5.tools.cdsl2llvm.scalarize_register_inputs", side_effect=lambda text, *args: text),
            ):
                files = run_pattern_gen(root, src, dest, xlen=32, mattr="+m,+gpr32v", immediate_operands=[])
            self.assertEqual(len(files), 3)
            contents = dest.with_suffix(".test-cg-sdag.ll").read_text()
            self.assertIn("-global-isel=0", contents)
            self.assertNotIn("-global-isel=1", contents)
            gisel = dest.with_suffix(".test-cg-gisel.ll").read_text()
            self.assertIn("-global-isel=1 -global-isel-abort=1", gisel)
            self.assertIn("compare.py mir", contents)
            self.assertIn("compare.py asm", contents)
            self.assertNotIn("FileCheck", contents)
            self.assertTrue(dest.with_suffix(".test-cg-compare.py").is_file())
