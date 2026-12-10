# SPDX-License-Identifier: Apache-2.0
"""PatternGen integration must include its private scalar DAG helpers."""

from pathlib import Path

import pytest
import yaml

from seal5.tools.cdsl2llvm import get_pattern_gen_patches


@pytest.mark.parametrize("scalar_helpers", [False, True])
def test_private_headers_in_generated_integration(tmp_path, scalar_helpers):
    src = tmp_path / "source"
    sources = {
        "llvm/include/llvm/CodeGen/GlobalISel/PatternGen.h": "// public header\n",
        "llvm/lib/CodeGen/GlobalISel/PatternGen.cpp": "// implementation\n",
    }
    if scalar_helpers:
        sources.update(
            {
                "llvm/lib/CodeGen/GlobalISel/ScalarPatternCanonicalization.h": "// scalar trees\n",
                "llvm/lib/CodeGen/GlobalISel/ScalarDAGPattern.h": '#include "ScalarPatternCanonicalization.h"\n',
            }
        )
    for name, content in sources.items():
        path = src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    settings = get_pattern_gen_patches(src, tmp_path)
    index = yaml.safe_load(Path(settings.index).read_text())
    serialized = str(index)
    artifacts = {entry["dest_path"]: entry for entry in index["artifacts"]}
    for name, content in sources.items():
        assert Path(artifacts[name]["src_path"]).read_text() == content
    if not scalar_helpers:
        assert "ScalarDAGPattern.h" not in serialized
        assert "ScalarPatternCanonicalization.h" not in serialized


def test_scalar_dag_link_dependencies(tmp_path):
    src = tmp_path / "source"
    helper = src / "llvm/lib/CodeGen/GlobalISel/ScalarDAGPattern.h"
    helper.parent.mkdir(parents=True)
    helper.write_text("// scalar extraction\n")
    settings = get_pattern_gen_patches(src, tmp_path)
    index = yaml.safe_load(Path(settings.index).read_text())
    patches = [
        entry
        for entry in index["artifacts"]
        if entry["dest_path"] == "llvm/lib/CodeGen/GlobalISel/CMakeLists.txt" and entry.get("append")
    ]
    assert len(patches) == 1
    assert "LLVM_LINK_COMPONENTS InstCombine ScalarOpts" in patches[0]["content"]


def test_generated_matcher_cmake_interface(tmp_path):
    import subprocess

    src = tmp_path / "source"
    graph = src / "llvm/lib/CodeGen/GlobalISel/PatternGenGISelTable.cpp"
    graph.parent.mkdir(parents=True)
    graph.write_text("// matcher extraction\n")
    settings = get_pattern_gen_patches(src, tmp_path)
    index = yaml.safe_load(Path(settings.index).read_text())
    patches = [
        entry
        for entry in index["artifacts"]
        if entry["dest_path"] == "llvm/utils/TableGen/CMakeLists.txt" and entry.get("append")
    ]
    assert len(patches) == 1
    cmake = tmp_path / "cmake"
    cmake.mkdir()
    (cmake / "dummy.cpp").write_text("int main() { return 0; }\n")
    tables = cmake / "tables.inc"
    tables.write_text("// generated table\n")
    (cmake / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.20)\nproject(ImportTest CXX)\n"
        "add_executable(llvm-tblgen dummy.cpp)\n"
        + patches[0]["content"]
        + "\nget_target_property(defs llvm-tblgen COMPILE_DEFINITIONS)\n"
        'file(WRITE "${CMAKE_BINARY_DIR}/definitions.txt" "${defs}")\n'
    )
    build = tmp_path / "build"
    command = [
        "cmake",
        "-S",
        str(cmake),
        "-B",
        str(build),
        "-DUSE_GENERATED_TABLES=ON",
        "-DPATTERNGEN_GISEL_TABLES=" + str(tables),
    ]
    subprocess.run(command, check=True, capture_output=True)
    definitions = (build / "definitions.txt").read_text()
    assert "USE_GENERATED_TABLES" in definitions
    assert 'PATTERNGEN_GISEL_TABLES="' + str(tables) + '"' in definitions
    tables.unlink()
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode != 0 and "Missing PatternGen tables" in result.stderr


@pytest.mark.parametrize("existing_sparse", [False, True])
@pytest.mark.parametrize("ref", ["main", "snapshot"])
def test_updated_dependency_refreshes_existing_sparse_checkout(tmp_path, existing_sparse, ref):
    import git
    from seal5.dependencies import CDSL2LLVMDependency

    origin = tmp_path / "origin"
    repo = git.Repo.init(origin)
    repo.git.symbolic_ref("HEAD", "refs/heads/main")
    paths = ["llvm/tools/pattern-gen/Parser.cpp", "llvm/include/llvm/Target/GlobalISel/Combine.td", "README.md"]
    for name in paths:
        path = origin / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("// support\n")
    repo.index.add(paths)
    actor = git.Actor("Test", "test@example.invalid")
    repo.index.commit("fixture", author=actor, committer=actor)
    repo.create_tag("snapshot")
    dependency = CDSL2LLVMDependency(clone_url=str(origin), ref=ref)
    checkout = tmp_path / "checkout"
    dependency.clone(checkout, sparse=existing_sparse, depth=1)
    cloned = git.Repo(checkout)
    if existing_sparse:
        cloned.git.sparse_checkout("set", "llvm/tools/pattern-gen")
        assert not (checkout / paths[1]).exists()
    dependency.clone(checkout)
    assert (checkout / paths[1]).read_text() == "// support\n"
    assert (
        cloned.git.config("--bool", "--get", "core.sparseCheckout", with_exceptions=False) == "true"
    ) == existing_sparse
