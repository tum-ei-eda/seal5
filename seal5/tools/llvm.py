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
"""Manage LLVM checkouts, builds, and lit tests."""

import re
import json
import os
import shutil
import shlex
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import List, Optional, Union

import git

from seal5 import utils
from seal5.logging import Logger
from seal5.tools.git import get_author_from_settings
from seal5.settings import GitSettings, CcacheSettings
from seal5.dependencies import apply_repository_override, CloneProgress

logger = Logger("tools")


def lookup_ccache():
    candidates = ["sccache", "ccache"]
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return found
    return None  # Not found


def update_excludes(repo: git.Repo, meta_dir: Path):
    repo_dir = Path(repo.git_dir).parent
    excludes_file = Path(repo.git_dir) / "info" / "exclude"
    is_rel = meta_dir.is_relative_to(repo_dir)
    if not is_rel:
        return
    rel_dir = meta_dir.relative_to(repo_dir)
    lines_to_add = [str(rel_dir)]
    if excludes_file.is_file():
        with excludes_file.open("r+") as f:
            lines = f.read().splitlines()
            for line_to_add in lines_to_add:
                if line_to_add.strip() not in lines:
                    f.write(line_to_add)
    else:
        # If file doesn't exist, create it
        excludes_file.parent.mkdir(parents=True, exist_ok=True)
        for line_to_add in lines_to_add:
            excludes_file.write_text(line_to_add)


def check_llvm_repo(path: Path):
    repo = git.Repo(path)
    if repo.is_dirty(untracked_files=True):
        # Filter out .seal5/ directory
        out = repo.git.status("--porcelain")
        lines = out.split("\n")
        dirty = []
        for line in lines:
            _, file = line.strip().split(" ", 1)
            if file == ".seal5/":
                continue
            if "generated/" in file:
                continue
            dirty.append(file)
        if len(dirty) > 0:
            logger.debug("Dirty files in LLVM repository: %s", ", ".join(dirty))
            return False

    return True


def open_llvm_repo(dest: Path, meta_dir: Optional[Path] = None):
    """Open an existing repository, allowing Seal5 metadata before the first clone."""
    if not dest.is_dir() or not utils.is_populated(dest):
        return None
    try:
        return git.Repo(dest)
    except git.InvalidGitRepositoryError:
        metadata = (meta_dir if meta_dir is not None else dest / ".seal5").resolve()
        if all(entry.resolve() == metadata and entry.is_dir() for entry in dest.iterdir()):
            return None
        raise


def clone_llvm_repo(
    dest: Path,
    clone_url: str,
    ref: Optional[str] = None,
    refresh: bool = False,
    label: str = "default",
    git_settings: GitSettings = None,
    depth: Optional[int] = None,
    default_major_version: int = 18,
    progress: bool = True,  # TODO: default to False and expose to flow.py
    meta_dir: Optional[Path] = None,
):
    sha = None
    version_info = {}
    repo = None
    clone_url = apply_repository_override(clone_url)
    repo = open_llvm_repo(dest, meta_dir)
    if repo is not None:
        if refresh:
            logger.debug("Refreshing LLVM repository: %s", dest)
            clone_url = apply_repository_override(clone_url)
            repo.remotes.origin.set_url(clone_url)
            repo.remotes.origin.fetch()
            if ref:
                repo.git.checkout(ref)
                if ref not in repo.tags:
                    repo.git.pull("origin", ref)
    else:
        logger.debug("Cloning LLVM repository: %s", clone_url)
        if progress:
            clone_progress = CloneProgress()
        else:
            clone_progress = None
        no_checkout = ref is not None
        branch = None
        depth = depth if depth is not None and depth >= 0 else None
        if depth is not None and ref is not None:
            # assert "llvmorg" in ref  # Needs to be a valid branch name, not a tag
            branch = ref
        # Git cannot clone directly into a directory containing pre-clone metadata.
        # Finish the clone separately so failures leave that metadata intact.
        with tempfile.TemporaryDirectory(prefix="seal5-llvm-clone-") as temporary:
            clone_dest = Path(temporary) / "llvm" if utils.is_populated(dest) else dest
            repo = git.Repo.clone_from(
                clone_url, clone_dest, no_checkout=no_checkout, branch=branch, depth=depth, progress=clone_progress
            )
            if clone_dest != dest:
                repo.close()
                for entry in clone_dest.iterdir():
                    if (dest / entry.name).exists():
                        raise FileExistsError(f"LLVM clone conflicts with existing metadata: {dest / entry.name}")
                for entry in clone_dest.iterdir():
                    shutil.move(str(entry), dest / entry.name)
                repo = git.Repo(dest)
        if ref:
            logger.debug("Checking out branch: %s", ref)
            repo.git.checkout(ref)
    # Set author in repo config
    author = get_author_from_settings(git_settings)
    with repo.config_writer() as writer:
        writer.set_value("user", "name", author.name)
        writer.set_value("user", "email", author.email)
    # repo.create_tag(f"seal5-{label}-base", "-f", author=author)
    repo.create_tag(f"seal5-{label}-base", force=True)
    # git describe --tags --match "llvmorg-[0-9]*.[0-9]*.[0-9]*"
    try:
        describe = repo.git.describe("--tags", "--match", "llvmorg-[0-9]*.[0-9]*.[0-9]*")
    except git.GitCommandError:
        describe = None
    if describe:
        splitted = describe.split("-", 3)
        base = splitted[0]
        assert base == "llvmorg"
        version = splitted[1]
        major, minor, patch = version.split(".")
        version_info["major"] = int(major)
        version_info["minor"] = int(minor)
        version_info["patch"] = int(patch)
        rest = splitted[2] if len(splitted) > 2 else ""
        if "rc" in rest:
            rc = rest.split("-", 1)[0][2:]
            version_info["rc"] = int(rc)
    else:
        if default_major_version is not None:
            version_info["major"] = default_major_version

    sha = repo.head.commit.hexsha
    return repo, sha, version_info


@contextmanager
def _build_progress(target, verbose):
    """Optional side channel for the monitor; failures must never affect a build."""
    filename = os.environ.get("SEAL5_BUILD_PROGRESS_FILE")
    output = logger.info if verbose else logger.debug
    # Distinguish consecutive builds of the same target even if a poll misses the reset.
    state = {"target": str(target or "all"), "state": "building", "started_at": time.time()}

    def publish():
        if not filename:
            return
        temporary = f"{filename}.{os.getpid()}.tmp"
        try:
            Path(temporary).write_text(json.dumps(state), encoding="utf-8")
            os.replace(temporary, filename)
        except OSError:
            try:
                Path(temporary).unlink(missing_ok=True)
            except OSError:
                pass

    def report(line):
        output(line)
        if not filename:
            return
        # Ninja's default [finished/total] or CMake Makefiles' [percent%].
        match = re.match(r"^\s*\[\s*(\d+)/(\d+)\]", line)
        if match and int(match[2]) > 0:
            completed, total = map(int, match.groups())
            state.update(completed=completed, total=total, percent=100 * completed / total)
        else:
            match = re.match(r"^\s*\[\s*(\d+)%\]", line)
            if not match:
                return
            state.update(percent=int(match[1]))
        publish()

    publish()
    try:
        yield report
    except BaseException:
        state.update(state="failed", finished_at=time.time())
        publish()
        raise
    else:
        state.update(state="finished", finished_at=time.time())
        publish()


def build_llvm(
    src: Path,
    dest: Path,
    target: str = "all",
    debug: Optional[bool] = None,
    use_ninja: Optional[bool] = None,
    verbose: bool = False,
    cmake_options: Optional[dict] = None,
    install: bool = False,
    install_dir: Optional[Union[str, Path]] = None,
    ccache_settings: Optional[CcacheSettings] = None,
    skip_configure: bool = False,
    cmake_extra_args: Optional[Union[str, List[str]]] = None,
    reduced: bool = False,
    strip: bool = False,
):
    if cmake_options is None:
        cmake_options = {}
    cmake_options = dict(cmake_options)
    # Avoid discovering an unrelated bundled Python with an incomplete stdlib.
    cmake_options.setdefault("Python3_EXECUTABLE", sys.executable)
    if install:
        assert install_dir is not None
        assert Path(install_dir).parent.is_dir()
        cmake_options["CMAKE_INSTALL_PREFIX"] = str(install_dir)
    env = os.environ.copy()
    if ccache_settings:
        if ccache_settings.enable:
            ccache_executable = ccache_settings.executable
            ccache_directory = ccache_settings.directory
            if ccache_executable is None:
                ccache_executable = "auto"

            if ccache_executable == "auto":
                ccache_executable = lookup_ccache()
                assert ccache_executable is not None, "Could not resolve ccache executable"
            cmake_options["CMAKE_C_COMPILER_LAUNCHER"] = ccache_executable
            cmake_options["CMAKE_CXX_COMPILER_LAUNCHER"] = ccache_executable
            if ccache_directory is not None:
                env["CCACHE_DIR"] = ccache_directory
    cmake_args = utils.get_cmake_args(cmake_options)
    if isinstance(cmake_extra_args, str):
        # Accept the demo's comma-separated options and shell-style quoted values.
        lexer = shlex.shlex(cmake_extra_args, posix=True)
        lexer.whitespace += ","
        lexer.whitespace_split = True
        lexer.commenters = ""
        cmake_extra_args = list(lexer)
    cmake_args.extend(cmake_extra_args or [])
    dest.mkdir(exist_ok=True)
    if not skip_configure:
        utils.cmake(
            src / "llvm",
            *cmake_args,
            use_ninja=use_ninja,
            debug=debug,
            cwd=dest,
            env=env,
            print_func=logger.info if verbose else logger.debug,
            live=True,
        )
    reduced_tools = [
        "clang",
        "llvm-config",
        "llc",
        "lld",
        "pattern-gen",
        "llvm-objdump",
        "llvm-as",
        "llvm-ar",
        "llvm-ranlib",
        "llvm-mc",
        "llvm-mca",
        "opt",
    ]
    if install:
        assert target is None
        do_strip = strip or str(cmake_options.get("CMAKE_INSTALL_DO_STRIP", False)).upper() in (
            "1",
            "ON",
            "TRUE",
            "YES",
            "Y",
        )
        if reduced:
            suffix = "-stripped" if do_strip else ""
            target = [f"install-{tool}{suffix}" for tool in reduced_tools] + ["install-clang-resource-headers"]
        else:
            target = "install/strip" if do_strip else "install"
    elif reduced and target in (None, "all"):
        # LLVM's lit configuration requires these even for a single test.
        # They are build-tree utilities, not part of the installed tool subset.
        target = reduced_tools + ["clang-resource-headers", "FileCheck", "count", "not"]
    with _build_progress(target, verbose) as report:
        utils.make(target=target, cwd=dest, print_func=report, live=True, use_ninja=use_ninja)


@contextmanager
def _test_path_progress(paths, mode):
    """Display completed tests, using lit's discovered total when available."""
    bar = None
    task = None
    if mode == "tqdm":
        from tqdm import tqdm

        bar = tqdm(total=len(paths), desc="Testing LLVM", unit="test")
    elif mode == "rich":
        from rich.progress import Progress, TextColumn, BarColumn, MofNCompleteColumn, TimeElapsedColumn

        bar = Progress(TextColumn("{task.description}"), BarColumn(), MofNCompleteColumn(), TimeElapsedColumn())
        bar.start()
        task = bar.add_task("Testing LLVM", total=len(paths))

    def update(path, completed=False, total=None):
        if mode == "tqdm":
            if total is not None:
                bar.total = total
            bar.set_description(f"Testing {Path(path).name}")
            if completed:
                bar.update(1)
        elif mode == "rich":
            bar.update(task, description=f"Testing {Path(path).name}", advance=int(completed), total=total)

    try:
        yield update
    finally:
        if mode == "tqdm":
            bar.close()
        elif mode == "rich":
            bar.stop()


def test_llvm(
    base: Path,
    build_dir: Path,
    test_paths: Optional[List[str]] = None,
    verbose: bool = False,
    unsupported_tests: Optional[List[str]] = None,
    progress: Optional[str] = None,
    parallel: int = 1,
):
    """Run lit, optionally collecting skips without including them in the score."""
    if isinstance(parallel, bool) or not isinstance(parallel, int) or parallel < 1:
        raise ValueError("parallel must be a positive integer")
    if progress not in (None, "none", "tqdm", "rich"):
        raise ValueError(f"Invalid test progress mode: {progress}")
    if test_paths is None:
        test_paths = []
    env = os.environ.copy()
    old_path = env["PATH"]
    env["PATH"] = f"{build_dir}/bin:{old_path}"
    lit_exe = build_dir / "bin" / "llvm-lit"
    passed_tests = []
    failing_tests = []
    files = []
    for test_path in test_paths:
        test_path = Path(test_path)
        test_file = test_path if test_path.is_absolute() else base / test_path
        if not test_path.is_absolute() and not test_file.exists():
            try:
                test_path = test_path.relative_to(base)
            except ValueError as exc:
                raise RuntimeError(f"Relative test path needs to be relative to base ({base}): {test_path}") from exc
            test_file = base / test_path
            assert test_file.exists()
        files.append(test_file)
    if not files:
        return passed_tests, failing_tests

    def handler(code, _out):
        return 0 if code == 1 else code

    result_pattern = re.compile(
        r"^(PASS|FLAKYPASS|XFAIL|FAIL|XPASS|UNRESOLVED|TIMEOUT|UNSUPPORTED): " r"[^\n]+? :: (.+) \(\d+ of (\d+)\)$",
        re.MULTILINE,
    )
    with _test_path_progress(files, progress) as update:

        def log_line(line):
            (logger.info if verbose else logger.debug)(line)
            for match in result_pattern.finditer(line):
                update(match[2], completed=True, total=int(match[3]))

        # All paths belong to one lit invocation: independent invocations race
        # while rewriting suite-wide .lit_test_times.txt, even for distinct files.
        # Let lit own the worker pool and write timing data once after completion.
        out = utils.python(
            lit_exe,
            "--verbose",  # Required for result collection even with quiet logging.
            f"--workers={parallel}",
            *files,
            print_func=log_line,
            live=True,
            env=env,
            handle_exit=handler,
        )
        results = result_pattern.findall(out)
        if not results:
            raise RuntimeError(f"lit produced no PASS/FAIL results for {files[0]}:\n{out}")

    # Lit reports in completion order; keep saved reports deterministic.
    for status, name, _total in sorted(results, key=lambda result: result[1]):
        if status == "UNSUPPORTED":
            if unsupported_tests is not None:
                unsupported_tests.append(name)
        elif status in ("PASS", "FLAKYPASS", "XFAIL"):
            passed_tests.append(name)
        else:
            failing_tests.append(name)

    return passed_tests, failing_tests


def detect_llvm_imm_types(llvm_dir: Union[str, Path]):
    # TODO: detect which ones are ImmLeafs!
    def get_grep_cmd(prefix):
        return f"grep -r \"def {prefix}imm\" llvm/lib/Target/RISCV | cut -d':' -f2 | tr -s ' ' | sed -e \"s/def //g\""

    def _parse_output(output):
        output = output.strip()
        return set(map(lambda x: x.strip(), output.splitlines()))

    uimm_types = _parse_output(
        utils.exec_getout(get_grep_cmd("u"), shell=True, print_func=lambda *_: None, live=False, cwd=llvm_dir)
    )
    simm_types = _parse_output(
        utils.exec_getout(get_grep_cmd("s"), shell=True, print_func=lambda *_: None, live=False, cwd=llvm_dir)
    )

    imm_types = uimm_types | simm_types
    return imm_types
