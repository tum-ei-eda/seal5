# SPDX-License-Identifier: Apache-2.0
"""Test PatternGen profile validation, fallback, and pattern merging."""

import json
from pathlib import Path

import pytest
import yaml

from seal5.tools.pattern_profiles import merge_profiles, run_profiles, validate_profiles

DECL = (
    "let hasSideEffects = 0, mayLoad = 0, mayStore = 0 in def TES"
    "T_ : RVInst_TEST<(outs GPR:$rd), (ins GPR:$a, GPR:$b)>;"
)
RULE = "def : Pat<(i32 (smin GPR:$a, GPR:$b)), (TEST_ GPR:$a, GPR:$b)>;"


def td(rule=RULE, predicate="HasTest", declaration=DECL):
    return f"let Predicates = [{predicate}] in {{\n{declaration}\n{rule}\n}}\n"


def test_merge_keeps_operand_mappings_predicates_and_gisel_eligibility():
    reversed_result = RULE.replace("(TEST_ GPR:$a, GPR:$b)", "(TEST_ GPR:$b, GPR:$a)")
    text, rules = merge_profiles(
        [
            ("first", td()),
            ("same", td(RULE.replace(" ", "  "))),
            ("order", td(reversed_result)),
            ("dag", td("let GISelShouldIgnore = 1 in " + RULE)),
        ]
    )
    assert len(rules) == 3
    assert rules[0]["profiles"] == ["first", "same"]
    assert text.count("def TEST_") == 1
    assert "GISelShouldIgnore" in text
    with pytest.raises(ValueError, match="predicates differ"):
        merge_profiles([("first", td()), ("other", td(predicate="Other"))])
    with pytest.raises(ValueError, match="declarations"):
        merge_profiles([("first", td()), ("other", td(declaration=DECL.replace("GPR:$a", "GPR32V2:$a")))])


@pytest.mark.parametrize(
    "profiles",
    [
        [],
        [{"name": "../escape"}],
        [{"name": "a"}, {"name": "a"}],
        [{"name": "a", "opt_level": True}],
        [{"name": "a", "opt_level": 4}],
        [{"name": "a", "features": ["+m,+v"]}],
        [{"name": "a", "unknown": 1}],
    ],
)
def test_reject_invalid_profiles(profiles):
    with pytest.raises(ValueError):
        validate_profiles(profiles)


def test_failed_attempt_is_recorded_and_success_is_published(tmp_path):
    calls = []

    def run(build, src, dest, **kwargs):
        calls.append(kwargs)
        Path(str(dest) + ".stats").write_text(
            yaml.safe_dump({"seal5": {"returncode": 1 if kwargs["opt_level"] == 0 else 0}})
        )
        if kwargs["opt_level"] == 0:
            dest.write_text("partial invalid output")
            raise AssertionError("unsupported helper")
        dest.write_text(td())
        dest.with_suffix(".ll").write_text("IR")
        test = dest.with_suffix(".test-cg-sdag.ll")
        test.write_text("; RUN: llc -mattr=+m")
        return [str(test)]

    output = tmp_path / "TEST.td"
    files = run_profiles(
        run,
        tmp_path,
        tmp_path / "TEST.core_desc",
        output,
        [{"name": "o0", "opt_level": 0}, {"name": "legal", "features": ["+seal5-minmax32"]}],
        {"skip_formats": True, "mattr": "+m", "generate_codegen_tests": True},
    )
    assert "smin" in output.read_text() and "partial invalid" not in output.read_text()
    assert Path(files[0]).parent == tmp_path
    manifest = json.loads(output.with_suffix(".profiles.json").read_text())
    assert [r["status"] for r in manifest["profiles"]] == ["failed", "success"]
    assert manifest["primary_profile"] == "legal"
    assert calls[1]["mattr"] == "+m,+seal5-minmax32"
    assert calls[1]["test_mattr"] == "+m"
    stats = yaml.safe_load(Path(str(output) + ".stats").read_text())["seal5"]
    assert stats["n_failed_profiles"] == 1
    assert stats["n_patterns"] == 1
    assert "n_patterns_matched" not in stats


def test_all_failed_profiles_leave_no_stale_success(tmp_path):
    dest = tmp_path / "TEST.td"
    dest.write_text(td())

    def fail(*args, **kwargs):
        raise AssertionError("failed")

    with pytest.raises(AssertionError, match="All PatternGen"):
        run_profiles(fail, tmp_path, tmp_path / "TEST.core_desc", dest, [{"name": "a"}], {"skip_formats": True})
    assert not dest.exists()
    stats = yaml.safe_load(Path(str(dest) + ".stats").read_text())["seal5"]
    assert stats["n_failed_profiles"] == 1 and stats["n_patterns"] == 0


def test_direct_gisel_backend_is_not_silently_merged(tmp_path):
    with pytest.raises(ValueError, match="TableGen patterns only"):
        run_profiles(
            None,
            tmp_path,
            tmp_path / "input",
            tmp_path / "out.td",
            [{"name": "a"}],
            {"skip_formats": True, "gisel_table": True},
        )


def test_public_api_dispatches_and_passes_opt_level(tmp_path, monkeypatch):
    from seal5.tools import cdsl2llvm
    import seal5.tools.pattern_profiles as profiles

    captured = {}

    def wrapper(run, build, src, dest, configured, kwargs):
        captured.update(kwargs)
        return ["test.ll"]

    monkeypatch.setattr(profiles, "run_profiles", wrapper)
    assert cdsl2llvm.run_pattern_gen(
        tmp_path, tmp_path / "x", tmp_path / "y", generation_profiles=[{"name": "base"}], skip_formats=True
    ) == ["test.ll"]
    assert "run_profiles" not in captured
    assert "generation_profiles" not in captured


def test_merged_profile_metrics_include_failures(tmp_path):
    from seal5.tools.pattern_metrics import instruction_metrics, aggregate

    dest = tmp_path / "x.td"
    Path(str(dest) + ".stats").write_text(
        yaml.safe_dump({"seal5": {"n_profiles": 2, "n_failed_profiles": 1, "n_patterns": 3}})
    )
    row = instruction_metrics(dest, "tablegen", "success")
    assert row["n_failed_generation_profiles"] == 1
    assert aggregate([row])["n_generation_profiles"] == 2


def test_budget_applied_after_merge_and_preserves_existing_exclusions(tmp_path):
    ignored = "let GISelShouldIgnore = 1 in " + RULE
    complex_rule = RULE.replace("(smin GPR:$a, GPR:$b)", "(smin (smax GPR:$a, GPR:$b), GPR:$b)")

    def run(build, src, dest, **kwargs):
        assert kwargs["gisel_max_expansion_nodes"] is None
        dest.write_text(td(ignored + "\n" + complex_rule))
        test = dest.with_suffix(".test-cg-gisel.ll")
        test.write_text("; RUN: llc %s\n")
        Path(str(dest) + ".stats").write_text(yaml.safe_dump({"seal5": {"generation_time_s": 0.1}}))
        return [str(test)]

    dest = tmp_path / "TEST.td"
    run_profiles(
        run,
        tmp_path,
        tmp_path / "input",
        dest,
        [{"name": "base"}, {"name": "other"}],
        {"skip_formats": True, "gisel_max_expansion_nodes": 1},
    )
    stats = yaml.safe_load(Path(str(dest) + ".stats").read_text())["seal5"]
    assert stats["n_gisel_budget_excluded_patterns"] == 1
    assert stats["n_patterns"] == 2
    assert stats["generation_time_s"] == pytest.approx(0.2)
    assert dest.read_text().count("GISelShouldIgnore = 1") == 2
    assert "UNSUPPORTED: true" in dest.with_suffix(".test-cg-gisel.ll").read_text()


def test_corev_model_profiles_are_opt_in_and_forwarded(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from seal5 import pass_list
    from seal5.settings import Seal5Settings

    config = Path(__file__).resolve().parents[1] / "examples/corev/cfg/XCoreVAlu.yml"
    settings = Seal5Settings.from_dict(yaml.safe_load(config.read_text()))
    profiles = settings.models["XCoreVAlu"].passes.overrides["behav_to_pat"]["generation_profiles"]
    assert profiles[0]["features"] == ["+seal5-minmax32"]
    captured = []
    monkeypatch.setattr(pass_list.utils, "python", lambda *args, **kwargs: captured.extend(args))
    monkeypatch.setattr(pass_list, "read_metrics", lambda path: {})
    (tmp_path / "test.seal5model").touch()
    pass_list.convert_behav_to_tablegen(
        "test",
        settings=SimpleNamespace(models_dir=tmp_path, temp_dir=tmp_path),
        formats=False,
        generation_profiles=profiles,
    )
    assert json.loads(captured[captured.index("--generation-profiles") + 1]) == profiles


def test_oversized_supplement_does_not_disable_primary_gisel_test(tmp_path):
    def run(build, src, dest, **kwargs):
        rule = (
            RULE
            if dest.parent.name == "primary"
            else RULE.replace("(smin GPR:$a, GPR:$b)", "(smin (smax GPR:$a, GPR:$b), GPR:$b)")
        )
        dest.write_text(td(rule))
        test = dest.with_suffix(".test-cg-gisel.ll")
        test.write_text("; RUN: llc %s\n")
        return [str(test)]

    dest = tmp_path / "TEST.td"
    run_profiles(
        run,
        tmp_path,
        tmp_path / "input",
        dest,
        [{"name": "primary"}, {"name": "supplement"}],
        {"skip_formats": True, "gisel_max_expansion_nodes": 1},
    )
    assert "UNSUPPORTED" not in dest.with_suffix(".test-cg-gisel.ll").read_text()
    manifest = json.loads(dest.with_suffix(".profiles.json").read_text())
    assert manifest["gisel_budget_excluded_patterns"] == 1
    assert manifest["primary_gisel_budget_excluded_patterns"] == 0
