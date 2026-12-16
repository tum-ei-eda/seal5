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
"""Generate the single-lane WCA extension by default, or use MULTI=1 for all lanes."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from seal5.utils import str2bool
from seal5.wrapper import run_seal5_flow

if __package__:
    from .cfu_wca.tests.generate import generate
else:
    from cfu_wca.tests.generate import generate

EXAMPLES_DIR = Path(__file__).resolve().parent
WCA_DIR = EXAMPLES_DIR / "cfu_wca"
MULTI = str2bool(os.environ.get("MULTI", "0"))
MODEL = "cfu_wca" if MULTI else "cfu_wca_single"
DEST_DIR = os.environ.get("DEST_DIR", "/tmp")
DEST = os.environ.get("DEST", f"{DEST_DIR}/seal5_llvm_{MODEL}").rstrip("/")

FILES = [
    WCA_DIR / "cdsl" / f"{MODEL}.core_desc",
    *sorted(path for path in (WCA_DIR / "tests").glob("*") if path.suffix in {".c", ".s", ".ll", ".mir"}),
    EXAMPLES_DIR / "common" / "cfg" / "llvm.yml",
    EXAMPLES_DIR / "common" / "cfg" / "filter.yml",
    EXAMPLES_DIR / "common" / "cfg" / "patches.yml",
    EXAMPLES_DIR / "common" / "cfg" / "tests.yml",
    EXAMPLES_DIR / "common" / "cfg" / "passes.yml",
    EXAMPLES_DIR / "common" / "cfg" / "git.yml",
    WCA_DIR / "cfg" / f"{MODEL}.yml",
]
# Seal5 copies the selected cases into its persistent .seal5/tests directory.
with TemporaryDirectory(prefix=MODEL + "-tests-") as directory:
    run_seal5_flow(
        FILES + generate(Path(directory), MULTI),
        name=MODEL,
        dest=DEST,
        llvm_ref=os.environ.get("LLVM_REF", "llvmorg-22.1.8"),
        lookup_paths=[EXAMPLES_DIR / "common" / "cdsl"],
    )
