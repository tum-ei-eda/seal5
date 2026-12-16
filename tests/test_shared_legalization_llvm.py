# SPDX-License-Identifier: Apache-2.0
"""Optional live LLVM validation, with no downloads or LLVM rebuild."""

import os
import shlex
import subprocess
import pytest
from seal5.settings import RISCVLegalizerSetting as Rule, RISCVLegalizerSettings as Rules
from seal5.backends.riscv_legalizer.writer import generate
from seal5.backends.riscv_legalizer.patch import unshare_builders


def test_live_llvm_gisel_rules(tmp_path):
    config = os.environ.get("SEAL5_TEST_LLVM_CONFIG")
    compiler = os.environ.get("SEAL5_TEST_CLANGXX")
    if not config or not compiler:
        pytest.skip("Set SEAL5_TEST_LLVM_CONFIG and SEAL5_TEST_CLANGXX for live legality queries")
    settings = {
        "common": Rules(
            ops=[
                Rule(name=["SMIN", "SMAX", "UMIN", "UMAX"], types=["v2i16", "v4i8"], onlyif="HasPacked", xlen=32),
                Rule(name="CTPOP", types="i32", onlyif="HasPacked", xlen=32),
                Rule(name="BITREVERSE", types="i32", onlyif="HasPacked", xlen=32, gisel_min_scalar=True),
                Rule(name=["ROTL", "ROTR"], types="i32", onlyif="HasPacked", xlen=32),
                Rule(name="SUB", types="i32", onlyif="HasPacked", xlen=32),
            ]
        ),
        "gisel": Rules(ops=[Rule(name="G_SMAX", types="v2i16", onlyif="HasPacked", xlen=32, action="lower")]),
    }
    rules = generate(settings, "gisel")
    base = """  getActionDefinitionsBuilder({G_SMIN, G_SMAX, G_UMIN, G_UMAX}).lower();
      getActionDefinitionsBuilder({G_ADD, G_SUB}).lower();
      getActionDefinitionsBuilder(G_CTPOP).lower();
      getActionDefinitionsBuilder(G_BITREVERSE).lower();
      getActionDefinitionsBuilder(G_ROTL).lower();
      getActionDefinitionsBuilder(G_ROTR).lower();
    """
    base = unshare_builders(base, {"G_SMIN", "G_SMAX", "G_UMIN", "G_UMAX", "G_SUB", "G_CTPOP"})
    source = (
        """#include "llvm/CodeGen/GlobalISel/LegalizerInfo.h"
    #include <cstdlib>
    #define CHECK(x) do { if (!(x)) std::abort(); } while (0)
    using namespace llvm;
    using namespace llvm::TargetOpcode;
    struct Target {
      bool enabled; bool rv64;
      bool hasPacked() const { return enabled; }
      bool is64Bit() const { return rv64; }
    };
    struct TestLegalizer : LegalizerInfo {
     TestLegalizer(Target ST) {
    """
        + rules
        + base
        + """ }
    };
    int main() {
     for (bool on : {false,true}) for (bool rv64 : {false,true}) {
      TestLegalizer LI({on,rv64});
      const LLT s32 = LLT::scalar(32);
      const LLT v2 = LLT::fixed_vector(2, LLT::scalar(16));
      const LLT v4 = LLT::fixed_vector(4, LLT::scalar(8));
      auto expected = on && !rv64 ? LegalizeActions::Legal : LegalizeActions::Lower;
      CHECK(LI.getAction({G_CTPOP,{s32}}).Action == expected);
      CHECK(LI.getAction({G_BITREVERSE,{s32}}).Action == expected);
      auto narrow = LI.getAction({G_BITREVERSE,{LLT::scalar(8)}});
      if (on && !rv64) {
       CHECK(narrow.Action == LegalizeActions::WidenScalar);
       CHECK(narrow.NewType == s32);
      } else {
       CHECK(narrow.Action == LegalizeActions::Lower);
      }
      CHECK(LI.getAction({G_BITREVERSE,{v4}}).Action == LegalizeActions::Lower);
      for (unsigned op : {G_ROTL, G_ROTR}) {
       CHECK(LI.getAction({op,{s32,s32}}).Action == expected);
       CHECK(LI.getAction({op,{s32,LLT::scalar(64)}}).Action == LegalizeActions::Lower);
       CHECK(LI.getAction({op,{LLT::scalar(16),s32}}).Action == LegalizeActions::Lower);
      }
      CHECK(LI.getAction({G_SUB,{s32}}).Action == expected);
      CHECK(LI.getAction({G_ADD,{s32}}).Action == LegalizeActions::Lower);
      for (auto op : {G_SMIN,G_SMAX,G_UMIN,G_UMAX}) {
       CHECK(LI.getAction({(unsigned)op,{v4}}).Action == expected);
       CHECK(LI.getAction({(unsigned)op,{v2}}).Action == (op==G_SMAX ? LegalizeActions::Lower : expected));
      }
     }
    }
    """
    )
    out = tmp_path / "queries.cpp"
    out.write_text(source)
    flags = shlex.split(
        subprocess.check_output([config, "--cxxflags", "--ldflags", "--libs", "globalisel", "--system-libs"], text=True)
    )
    if subprocess.check_output([config, "--assertion-mode"], text=True).strip() == "OFF":
        flags.append("-DNDEBUG")  # LegalizeRuleSet has debug-only data members: match the library ABI.
    executable = tmp_path / "queries"
    subprocess.run([compiler, str(out), "-o", str(executable), *flags], check=True)
    subprocess.run([str(executable)], check=True)
