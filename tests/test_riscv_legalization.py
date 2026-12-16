"""Check shared and selector-specific RISC-V legalization rules."""

import unittest
from seal5.settings import RISCVLegalizerSetting as Rule, RISCVLegalizerSettings as Rules
from seal5.backends.riscv_legalizer.writer import generate
from seal5.backends.riscv_gisel_legalizer.writer import gen_riscv_gisel_legalizer_str


class LegalizationTests(unittest.TestCase):
    def test_shared_rule_guards_both_selectors(self):
        s = {"common": Rules(ops=[Rule(name="CTPOP", types="i32", onlyif="HasVendorExample", xlen=32)])}
        self.assertIn("if (Subtarget.hasVendorExample() && !Subtarget.is64Bit())", generate(s, "dagisel"))
        self.assertIn("setOperationAction(ISD::CTPOP, MVT::i32, Legal)", generate(s, "dagisel"))
        self.assertIn("if (ST.hasVendorExample() && !ST.is64Bit())", generate(s, "gisel"))
        self.assertIn("TargetOpcode::G_CTPOP).legalFor({LLT::scalar(32)})", generate(s, "gisel"))

    def test_override_does_not_change_other_selector(self):
        s = {
            "common": Rules(ops=[Rule(name="SMAX", types=["v2i16", "v4i8"])]),
            "gisel": Rules(ops=[Rule(name="G_SMAX", types="v2i16", action="lower")]),
        }
        self.assertEqual(generate(s, "dagisel").count(", Legal);"), 2)
        out = generate(s, "gisel")
        self.assertEqual(out.count("lowerFor"), 1)
        self.assertEqual(out.count("legalFor"), 1)

    def test_rotate_amount_matches_value_type(self):
        rules = {
            "common": Rules(ops=[Rule(name=["ROTL", "ROTR"], types=["i32", "i64"])]),
            "gisel": Rules(ops=[Rule(name="G_ROTL", types="i32", action="lower")]),
        }
        dag = generate(rules, "dagisel")
        gisel = generate(rules, "gisel")
        for op in ("ROTL", "ROTR"):
            for width in (32, 64):
                self.assertIn(f"setOperationAction(ISD::{op}, MVT::i{width}, Legal)", dag)
                action = "lowerFor" if (op, width) == ("ROTL", 32) else "legalFor"
                ty = f"LLT::scalar({width})"
                types = "{{" + ty + ", " + ty + "}}"
                self.assertIn(f"TargetOpcode::G_{op}).{action}({types})", gisel)

    def test_legacy_scalar_string_and_opcode_list(self):
        r = Rules(ops=[Rule(name=["G_ADD", "G_SUB"], types="s32")])
        out = gen_riscv_gisel_legalizer_str(r)
        self.assertEqual(out.count("legalFor"), 2)
        self.assertNotIn("ISD::", out)

    def test_shared_multi_type_operations_fail_explicitly(self):
        for name in ("SHL", "SRL", "SRA", "G_SHL"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                generate({"common": Rules(ops=[Rule(name=name, types="i32")])}, "gisel")

    def test_invalid_configuration_rejected(self):
        for rule in [
            Rule(name="UNKNOWN", types="i32"),
            Rule(name="CTPOP", types="bad"),
            Rule(name="CTPOP", types="i32", xlen=16),
            Rule(name="CTPOP", types="i32", onlyif="bad();"),
            Rule(name="CTPOP", types="i32", action="expand"),
        ]:
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                generate({"common": Rules(ops=[rule])}, "dagisel")
        with self.assertRaises(ValueError):
            generate({"iseldag": Rules()}, "gisel")

    def test_conflicting_rules_rejected(self):
        with self.assertRaises(ValueError):
            generate(
                {
                    "gisel": Rules(
                        ops=[Rule(name="G_ADD", types="s32"), Rule(name="G_ADD", types="s32", action="lower")]
                    )
                },
                "gisel",
            )

    def test_empty_configuration(self):
        self.assertEqual(generate(None, "dagisel"), "")
        self.assertEqual(generate({}, "gisel"), "")


if __name__ == "__main__":
    unittest.main()
