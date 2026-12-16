# SPDX-License-Identifier: Apache-2.0
"""Equivalent patterns must not require mutually exclusive encodings."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from seal5.backends.patterngen.writer import allow_equivalent_encodings


class ZeroAliasTests(unittest.TestCase):
    def write(self, root, name, pattern, predicate="HasExample", flags="mayLoad = 0, mayStore = 0", ir=None):
        dest = root / f"{name}.td"
        dest.write_text(
            f"let Predicates = [{predicate}] in {{\nlet hasSideEffects = 0, {flags}, "
            'isBranch = 0, isTerminator = 0, Constraints = "" in '
            f"def {name}_ : RVInst_{name}<(outs GPR:$rd), (ins GPR:$a)>;\n}}\n"
        )
        suffixes = ["_0", "_1"] if ir is None else [""]
        if ir is not None:
            dest.with_suffix(".ll").write_text(f"define i32 @impl{name}(i32 %a) {{\n  {ir}\n  ret i32 %v\n}}\n")
        Path(str(dest) + ".out").write_text(f"Pattern for {name}{suffixes[0]} [test.{name}]: {pattern}\n")
        test = dest.with_suffix(".test-cg.ll")
        test.write_text(
            "\n".join(
                f"define void @impl{name}{suffix}() {{\n"
                f"  ; RV32-MIR: {{{{^ *[^;]*}}}} {name}_{{{{[ ,]}}}}\n"
                f"  ; RV32-ASM: test.{name}\n  ret void\n}}"
                for suffix in suffixes
            )
        )
        return SimpleNamespace(name=name), test

    def test_unspecialized_patterns_require_identical_ir(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pattern = "(srl GPR:$a, (i32 3))"
            ir = "%v = lshr i32 %a, 3"
            a, a_test = self.write(root, "A", pattern, ir=ir)
            b, b_test = self.write(root, "B", pattern, ir=ir)
            c, c_test = self.write(root, "C", pattern, ir="%v = lshr i32 %a, 4")
            before = c_test.read_text()
            allow_equivalent_encodings(root, [a, b, c])
            for test in (a_test, b_test):
                self.assertIn("{{(A_|B_)}}", test.read_text())
                self.assertIn(r"{{(test\.A|test\.B)([ \t]|$)}}", test.read_text())
            self.assertEqual(c_test.read_text(), before)

    def test_equivalent_zero_trees_allow_both_encodings_only_at_zero(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            a, a_test = self.write(root, "A", "(add GPR:$a, GPR:$b)")
            b, b_test = self.write(root, "B", "(add GPR:$a, GPR:$b)")
            allow_equivalent_encodings(root, [a, b])
            for test in (a_test, b_test):
                zero, nonzero = test.read_text().split("define void @impl" + test.stem.split(".")[0] + "_1")
                self.assertIn("{{(A_|B_)}}", zero)
                self.assertIn(r"{{(test\.A|test\.B)([ \t]|$)}}", zero)
                self.assertNotIn("A_|B_", nonzero)
            before = a_test.read_text()
            allow_equivalent_encodings(root, [a, b])
            self.assertEqual(a_test.read_text(), before)

    def test_different_semantics_predicates_and_memory_keep_exact_checks(self):
        for options in (
            {"pattern": "(sub GPR:$a, GPR:$b)"},
            {"pattern": "(add GPR:$a, GPR:$b)", "predicate": "HasOther"},
            {"pattern": "(add GPR:$a, GPR:$b)", "flags": "mayLoad = 1, mayStore = 0"},
        ):
            with self.subTest(options=options), TemporaryDirectory() as directory:
                root = Path(directory)
                a, test = self.write(root, "A", "(add GPR:$a, GPR:$b)")
                b, _ = self.write(root, "B", **options)
                before = test.read_text()
                allow_equivalent_encodings(root, [a, b])
                self.assertEqual(test.read_text(), before)


if __name__ == "__main__":
    unittest.main()
