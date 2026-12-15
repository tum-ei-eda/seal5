# SPDX-License-Identifier: Apache-2.0
"""Failure diagnostics survive incomplete reports and early demo errors."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tarfile

spec = importlib.util.spec_from_file_location(
    "collect_ci_artifacts", Path(__file__).resolve().parents[1] / "scripts/collect_ci_artifacts.py"
)
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)


def test_failed_report_still_archives_and_summarizes(tmp_path, monkeypatch):
    llvm_dir = tmp_path / "llvm"
    meta = llvm_dir / ".seal5"
    meta.mkdir(parents=True)
    (meta / "settings.yml").write_text("{}")
    for name in ("inputs", "models", "logs", "build", "install", "deps", "cache", "temp"):
        (meta / name).mkdir()
        (meta / name / "file").write_text(name)
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "stage_times.md").write_text("partial timing")

    def fail_report(command, **kwargs):
        assert "--keep-going" in command
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(collector.subprocess, "run", fail_report)
    archive = tmp_path / "meta.tar.gz"
    summary = tmp_path / "summary.md"
    collector.collect(llvm_dir, reports, archive, summary, "failure")
    with tarfile.open(archive) as source:
        names = source.getnames()
    assert "settings.yml" in names and "models/file" in names
    assert not any(name.split("/")[0] in {"build", "install", "deps", "cache", "temp"} for name in names)
    assert "partial timing" in summary.read_text()
    assert "could not be recovered" in summary.read_text()
    assert "Partial diagnostics" in summary.read_text()


def test_early_failure_has_summary_without_metadata(tmp_path):
    summary = tmp_path / "summary.md"
    collector.collect(tmp_path / "missing", tmp_path / "reports", tmp_path / "meta.tar.gz", summary, "failure")
    assert "metadata was not created" in summary.read_text()


def test_success_reuses_archive_and_reports(tmp_path, monkeypatch):
    (tmp_path / ".seal5").mkdir()
    archive = tmp_path / "meta.tar.gz"
    archive.write_bytes(b"existing export")
    monkeypatch.setattr(collector.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no rerun")))
    collector.collect(tmp_path, tmp_path / "reports", archive, None, "success")
    assert archive.read_bytes() == b"existing export"
