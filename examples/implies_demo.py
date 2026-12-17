# SPDX-License-Identifier: Apache-2.0
"""Check grouped RISC-V extension attributes with a seven-child ISAAC fixture."""
import os
from pathlib import Path

from seal5.wrapper import run_seal5_flow

EXAMPLES = Path(__file__).resolve().parent
FILES = [
    EXAMPLES / "implies/XIsaac.core_desc",
    *[EXAMPLES / "common/cfg" / f"{name}.yml" for name in ("llvm", "filter", "patches", "tests", "passes", "git")],
]
run_seal5_flow(
    FILES,
    name="implies",
    dest=os.environ.get("DEST", "/tmp/seal5_llvm_implies"),
    lookup_paths=[EXAMPLES / "common/cdsl/rv_base"],
    skip_patterns=True,
)
