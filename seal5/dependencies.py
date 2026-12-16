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
"""Select and fetch compatible versions of M2-ISA-R and CoreDSL2LLVM."""

from typing import Optional, List, Union
from pathlib import Path
import os
import re

import git
from git import RemoteProgress
from tqdm import tqdm

from seal5.logging import Logger
from seal5.settings import LLVMVersion
from seal5.utils import is_populated

# from .tools.llvm import CloneProgress  # TODO: move to other file

logger = Logger("dependencies")


class CloneProgress(RemoteProgress):
    def __init__(self):
        super().__init__()
        self.pbar = tqdm()

    def update(self, op_code, cur_count, max_count=None, message=""):
        self.pbar.total = max_count
        self.pbar.n = cur_count
        self.pbar.refresh()


class Dependency:
    pass


class SubstituteRepoURL:
    def __init__(self):
        self.repo_map = {}
        for var, val in os.environ.items():
            if var[:9] == "REPO_URL_":
                self.repo_map[var[9:]] = val

    def url(self, url: str):
        # substitute shell-incompatible chars in url
        key = re.sub("[-#?.,/]", "_", url)
        for var, val in self.repo_map.items():
            if key.find(var) >= 0:
                return val
        return url


substitute_repo_url = SubstituteRepoURL()


def apply_repository_override(url: str):
    return substitute_repo_url.url(url)


class GitDependency(Dependency):
    def __init__(self, name: str, clone_url: str, ref: Optional[str] = None, recursive: bool = False):
        self.name: str = name
        self.clone_url = apply_repository_override(clone_url)
        self.ref: Optional[str] = ref
        self.recursive: bool = recursive

    def clone(
        self,
        dest: Path,
        overwrite: bool = False,
        depth: Optional[int] = None,
        progress: bool = False,
        sparse: bool = False,
        sparse_filter=None,
    ):
        del overwrite  # TODO: rename to override
        if is_populated(dest):
            logger.debug("Updating repository: %s", dest)
            repo = git.Repo(dest)
            repo.remotes.origin.set_url(self.clone_url)
            repo.remotes.origin.fetch()
            repo.git.checkout(self.ref)
            repo.git.pull("origin", self.ref)
            # Refresh an existing sparse checkout when imported support grows.
            # Do not turn a caller-maintained full checkout into a sparse one.
            if sparse and repo.git.config("--bool", "--get", "core.sparseCheckout", with_exceptions=False) == "true":
                assert sparse_filter is not None
                assert isinstance(sparse_filter, list)
                repo.git.sparse_checkout("set", *sparse_filter)
            return
        logger.debug("Cloning repository: %s", self.clone_url)
        if progress:
            clone_progress = CloneProgress()
        else:
            clone_progress = None
        no_checkout = self.ref is not None or sparse
        branch = None
        if depth is not None and self.ref is not None:
            branch = self.ref
        repo = git.Repo.clone_from(
            self.clone_url,
            dest,
            recursive=self.recursive,
            no_checkout=no_checkout,
            depth=depth,
            branch=branch,
            progress=clone_progress,
            sparse=sparse,
        )
        if self.ref:
            logger.debug("Checking out: %s", self.ref)
            repo.git.checkout(self.ref)
        if sparse:
            repo.git.sparse_checkout("init", "--cone")
            assert sparse_filter is not None
            assert isinstance(sparse_filter, list)
            repo.git.sparse_checkout("set", *sparse_filter)


class M2ISARDependency(GitDependency):
    # def __init__(self, clone_url="https://github.com/tum-ei-eda/M2-ISA-R.git", ref="coredsl_exceptions"):
    def __init__(self, clone_url="https://github.com/PhilippvK/M2-ISA-R-private.git", ref="seal5"):
        super().__init__("m2isar", clone_url, ref=ref)


DEFAULT_CDSL2LLVM_DIRS = [
    "llvm/tools/pattern-gen",
    "llvm/lib/CodeGen",
    "llvm/include/llvm/CodeGen",
    "llvm/include/llvm/Target/GlobalISel",
    "llvm/lib/Target/RISCV",
    "llvm/utils/TableGen",
]


def pick_coredsl2llvm_ref(ref: str, llvm_version: LLVMVersion):
    if ref is not None:
        return ref

    # auto
    if llvm_version is None:
        # TODO: warning
        return "philippvk5"

    major, minor, patch = llvm_version.triple

    # TODO: auto-lookup ref after clone?
    if major == 23:
        ref = "llvm-23.1.3"
    elif major == 22:
        ref = "llvm-22.1.8"
    elif major == 21:
        ref = "llvm-21.1.7"
    elif major == 20:
        ref = "llvm-20.1.0"
    elif major == 19:
        ref = "llvm-19.1.0"
    elif major == 18:
        ref = "philippvk5"

    assert ref is not None, f"Could not find a CoreDSL2LLVM ref for LLVM version {major}.{minor}.{patch}"

    return ref


class CDSL2LLVMDependency(GitDependency):
    # def __init__(self, clone_url="https://github.com/mathis-s/CoreDSL2LLVM.git", ref="main"):
    # def __init__(self, clone_url="https://github.com/PhilippvK/CoreDSL2LLVM.git", ref="philippvk5"):
    def __init__(self, clone_url="https://github.com/PhilippvK/CoreDSL2LLVM.git", ref=None, llvm_version=None):
        super().__init__("cdsl2llvm", clone_url, ref=pick_coredsl2llvm_ref(ref, llvm_version))

    def clone(
        self,
        dest: Path,
        overwrite: bool = False,
        depth: Optional[int] = None,
        progress: bool = False,
        sparse: bool = True,
        sparse_filter: Optional[List[Union[str, Path]]] = None,
    ):
        if sparse and sparse_filter is None:
            sparse_filter = DEFAULT_CDSL2LLVM_DIRS
        super().clone(
            dest, overwrite=overwrite, depth=depth, progress=progress, sparse=sparse, sparse_filter=sparse_filter
        )


# m2isar_dependency = M2ISARDependency()
# cdsl2llvm_dependency = CDSL2LLVMDependency()
