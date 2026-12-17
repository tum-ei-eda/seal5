#
# Copyright (c) 2023 TUM Department of Electrical and Computer Engineering.
#
# This file is part of Seal5.
# See https://github.com/tum-ei-eda/seal5.git for further info.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Generate LLVM support for the CORE-V instruction set extensions."""

import os

from pathlib import Path

from seal5.wrapper import LLVM_REF, run_seal5_flow

EXAMPLES_DIR = Path(os.path.dirname(os.path.realpath(__file__)))
DEST_DIR = os.environ.get("DEST_DIR", "/tmp")
DEST = os.environ.get("DEST", DEST_DIR + "/seal5_llvm_corev").rstrip("/")

FILES = [
    # CoreDSL inputs
    EXAMPLES_DIR / "corev" / "cdsl" / "XCoreVMac.core_desc",
    EXAMPLES_DIR / "corev" / "cdsl" / "XCoreVAlu.core_desc",
    EXAMPLES_DIR / "corev" / "inputs" / "XCoreVBitmanip.core_desc",
    EXAMPLES_DIR / "corev" / "cdsl" / "XCoreVSimd.core_desc",
    EXAMPLES_DIR / "corev" / "cdsl" / "XCoreVMem.core_desc",
    EXAMPLES_DIR / "corev" / "cdsl" / "XCoreVBranchImmediate.core_desc",
    # Test inputs
    EXAMPLES_DIR / "corev" / "tests" / "alu" / "*.c",
    EXAMPLES_DIR / "corev" / "tests" / "alu" / "*.s",
    EXAMPLES_DIR / "corev" / "tests" / "alu" / "*.ll",
    EXAMPLES_DIR / "corev" / "tests" / "mac" / "*.c",
    EXAMPLES_DIR / "corev" / "tests" / "mac" / "*.s",
    EXAMPLES_DIR / "corev" / "tests" / "mac" / "*.ll",
    EXAMPLES_DIR / "corev" / "tests" / "bitmanip" / "*.s",
    EXAMPLES_DIR / "corev" / "tests" / "bitmanip" / "*.ll",
    EXAMPLES_DIR / "corev" / "tests" / "bi" / "*.s",
    EXAMPLES_DIR / "corev" / "tests" / "bi" / "*.ll",
    EXAMPLES_DIR / "corev" / "tests" / "simd" / "*.s",
    EXAMPLES_DIR / "corev" / "tests" / "simd" / "*.ll",
    EXAMPLES_DIR / "corev" / "tests" / "mem" / "*.s",
    EXAMPLES_DIR / "corev" / "tests" / "mem" / "*.ll",
    # YAML inputs
    EXAMPLES_DIR / "corev" / "cfg" / "aliases.yml",
    EXAMPLES_DIR / "corev" / "cfg" / "XCoreVMac.yml",
    EXAMPLES_DIR / "corev" / "cfg" / "XCoreVAlu.yml",
    EXAMPLES_DIR / "corev" / "cfg" / "XCoreVBitmanip.yml",
    EXAMPLES_DIR / "corev" / "cfg" / "XCoreVSimd.yml",
    EXAMPLES_DIR / "corev" / "cfg" / "XCoreVMem.yml",
    EXAMPLES_DIR / "corev" / "cfg" / "XCoreVBranchImmediate.yml",
    EXAMPLES_DIR / "corev" / "cfg" / "filter.yml",
    EXAMPLES_DIR / "corev" / "cfg" / "riscv.yml",
    EXAMPLES_DIR / "common" / "cfg" / "llvm.yml",
    EXAMPLES_DIR / "common" / "cfg" / "patches.yml",
    EXAMPLES_DIR / "common" / "cfg" / "tests.yml",
    EXAMPLES_DIR / "common" / "cfg" / "passes.yml",
    EXAMPLES_DIR / "common" / "cfg" / "git.yml",
]
if LLVM_REF.startswith(("llvmorg-21.", "llvmorg-22.", "llvmorg-23.")):
    LLVM_MAJOR = LLVM_REF.removeprefix("llvmorg-").split(".")[0]
    FILES.append(EXAMPLES_DIR / "corev" / "cfg" / "corev.yml")
    FILES.append(EXAMPLES_DIR / "corev" / "tests" / "compat" / "*.ll")
    FILES.append(EXAMPLES_DIR / "corev" / "tests" / "simd" / "semantic-dot" / "*.ll")
    FILES.append(EXAMPLES_DIR / "corev" / "cfg" / f"llvm{LLVM_MAJOR}.yml")
    if LLVM_MAJOR == "22":
        FILES.append(EXAMPLES_DIR / "corev" / "tests" / "llvm22" / "packed-extract.ll")
        FILES.append(EXAMPLES_DIR / "corev" / "tests" / "llvm22" / "packed-deinterleave.ll")
        FILES.append(EXAMPLES_DIR / "corev" / "tests" / "llvm22" / "live-upper-insert.ll")
        FILES.append(EXAMPLES_DIR / "corev" / "tests" / "llvm22" / "gather-profitability.c")
        FILES.append(EXAMPLES_DIR / "corev" / "tests" / "llvm22" / "cv32e40p-speed-tuning.c")
    FILES.append(EXAMPLES_DIR / "corev" / "tests" / "simd" / "*.c")

run_seal5_flow(FILES, name="corev", dest=DEST, lookup_paths=[EXAMPLES_DIR / "common/cdsl/rv_base"])
