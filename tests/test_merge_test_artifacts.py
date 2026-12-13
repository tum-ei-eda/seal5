"""The weekly report merge must preserve result counts across coverage schemas."""

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest


@pytest.mark.parametrize("observed_counts", [False, True])
@pytest.mark.parametrize("optional", [0, 1])
def test_merge_results_and_coverage(tmp_path, monkeypatch, observed_counts, optional):
    script = Path(__file__).resolve().parents[1] / "examples/merge_test_artifacts.py"
    spec = importlib.util.spec_from_file_location("merge_test_artifacts", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    key = dict(model="M", set="S", xlen=32, instr="I")
    rows = {
        "status": dict(key, n_success=1, n_failed=0, n_skipped=0, n_total=1, status="success"),
        "properties": dict(key, enc_format="R", opcode="custom"),
        "results": dict(key, n_pass=2, n_fail=1, n_tests=3, state="bad"),
        "coverage": dict(
            key, n_exists=1, n_required=1, n_optional=optional, n_required_exists=1, n_optional_exists=0, coverage="ok"
        ),
    }
    if observed_counts:
        rows["coverage"].update(n_pass=7, n_fail=5, n_unsupported=0)
    paths = []
    for name, row in rows.items():
        path = tmp_path / (name + ".csv")
        pd.DataFrame([row]).to_csv(path, index=False)
        paths.append(str(path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", [str(script), *paths])
    module.main()
    result = (tmp_path / "Grouped_stat_prop_result_test.html").read_text()
    assert "2 / 1" in result and "bad" in result
    if observed_counts:
        assert "n_pass_coverage" in (tmp_path / "Grouped_stat_prop_result_all.html").read_text()
    if optional == 0:
        assert "N/A" in (tmp_path / "Grouped_stat_prop_result_cv.html").read_text()
