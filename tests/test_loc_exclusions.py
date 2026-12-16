# SPDX-License-Identifier: Apache-2.0
"""Generator-only accounting must retain runtime edits in the same source file."""

import git
import pytest

from seal5.backends.report.loc.writer import compiler_changes, exclusion_reason
from seal5.settings import SourceMetricsSettings


def test_shared_file_exclusions_and_deletions(tmp_path):
    repo = git.Repo.init(tmp_path)
    with repo.config_writer() as config:
        config.set_value("user", "name", "Test")
        config.set_value("user", "email", "test@example.com")
    path = tmp_path / "shared.cpp"
    path.write_text("int baseline;\n")
    repo.index.add(["shared.cpp"])
    base = repo.index.commit("base").hexsha
    path.write_text("int generator;\n")
    repo.index.add(["shared.cpp"])
    tool = repo.index.commit("generator").hexsha
    path.write_text("int generator;\nint runtime;\n")
    repo.index.add(["shared.cpp"])
    runtime = repo.index.commit("runtime").hexsha
    provenance = {
        tool: [dict(patch="pattern_gen_support", scope="global")],
        runtime: [dict(patch="pattern_gen_backend_support", scope="global")],
    }
    _, rows = compiler_changes(tmp_path, base, provenance, SourceMetricsSettings())
    excluded = [r for r in rows[0]["attribution"] if r["excluded"]]
    included = [r for r in rows[0]["attribution"] if not r["excluded"]]
    assert sum(r["added_loc"] for r in excluded) == 1
    assert sum(r["removed_loc"] for r in excluded) == 1
    assert sum(r["added_loc"] for r in included) == 1
    _, unfiltered = compiler_changes(
        tmp_path, base, provenance, SourceMetricsSettings(exclude_generator_infrastructure=False)
    )
    assert all(not r["excluded"] for r in unfiltered[0]["attribution"])
    repo.close()


def test_narrow_defaults_and_explicit_rules():
    options = SourceMetricsSettings()
    assert exclusion_reason("llvm/tools/pattern-gen/main.cpp", [], options)
    assert exclusion_reason("llvm/lib/CodeGen/GlobalISel/PatternGen.cpp", [], options)
    assert not exclusion_reason("llvm/utils/TableGen/seal5/X/matcher.inc", [], options)
    assert not exclusion_reason("llvm/lib/Target/RISCV/RISCVISelLowering.cpp", [], options)
    mixed = [dict(patch="pattern_gen_support"), dict(patch="runtime")]
    assert not exclusion_reason("shared.cpp", mixed, options)
    options.exclude_paths = ["custom/tool/*"]
    options.exclude_patches = ["custom", "runtime"]
    assert exclusion_reason("custom/tool/test.cpp", [], options)
    assert exclusion_reason("shared.cpp", [dict(patch="custom")], options)
    assert not exclusion_reason("shared.cpp", [], options)


@pytest.mark.parametrize(
    "path,expected",
    [
        ("InstrInfo.td", "TableGen"),
        ("ISel.cpp", "C++"),
        ("helper.cc", "C++"),
        ("Info.h", "C++"),
        ("Generated.inc", "C++"),
        ("CMakeLists.txt", "Other"),
        ("helper.py", "Other"),
        ("library.c", "Other"),
        ("test.ll", "Other"),
    ],
)
def test_source_language(path, expected):
    from seal5.backends.report.loc.writer import source_language

    assert source_language(path) == expected


def test_file_language_counts_are_disjoint():
    from seal5.backends.report.loc.writer import compiler_file_languages

    def file(status, language, flags, group="compiler"):
        return dict(status=status, language=language, group=group, attribution=[dict(excluded=flag) for flag in flags])

    rows = [
        file("A", "TableGen", [False, False]),
        file("M", "C++", [False, True]),
        file("D", "C++", [True]),
        file("M", "Other", []),
        file("A", "Other", [False], group="tests"),
    ]
    result = compiler_file_languages(rows)
    by_key = {(r["accounting"], r["language"]): r for r in result}
    assert by_key[("Included only", "TableGen")]["added_files"] == 1
    assert by_key[("Mixed", "C++")]["modified_files"] == 1
    assert by_key[("Excluded only", "C++")]["deleted_files"] == 1
    assert by_key[("No counted lines", "Other")]["modified_files"] == 1
    assert by_key[("Unfiltered", "Other")]["added_files"] == 0
    for language in ("TableGen", "C++", "Other"):
        for metric in ("added_files", "modified_files", "deleted_files"):
            assert by_key[("Unfiltered", language)][metric] == sum(
                row[metric] for row in result if row["language"] == language and row["accounting"] != "Unfiltered"
            )
