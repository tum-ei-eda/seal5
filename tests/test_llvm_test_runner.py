"""Quiet console logging must not discard successful lit test results."""

from seal5.tools import llvm


def test_quiet_runner_requests_and_records_pass_lines(tmp_path, monkeypatch):
    source = tmp_path / "example.ll"
    source.write_text("; fixture\n")
    seen = []

    def execute(*args, **kwargs):
        seen.append(args)
        assert "--verbose" in args
        return "PASS: LLVM :: example.ll (1 of 1)\n"

    monkeypatch.setattr(llvm.utils, "exec_getout", execute)
    passed, failed = llvm.test_llvm(tmp_path, tmp_path / "build", [str(source)], verbose=False)
    assert len(seen) == 1
    assert passed == ["example.ll"]
    assert failed == []


def test_lit_startup_failure_cannot_report_success(tmp_path, monkeypatch):
    import pytest

    source = tmp_path / "example.ll"
    source.write_text("; fixture\n")
    monkeypatch.setattr(llvm.utils, "exec_getout", lambda *args, **kwargs: "Traceback: missing standard library")
    with pytest.raises(RuntimeError, match="no PASS/FAIL results"):
        llvm.test_llvm(tmp_path, tmp_path / "build", [str(source)])


def test_reduced_build_includes_required_lit_utilities(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(llvm.utils, "make", lambda *args, **kwargs: seen.append(kwargs["target"]))
    llvm.build_llvm(tmp_path, tmp_path / "build", skip_configure=True, reduced=True)
    assert "count" in seen[0] and "not" in seen[0]


def test_reduced_install_excludes_build_only_utilities(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(llvm.utils, "make", lambda *args, **kwargs: seen.append(kwargs["target"]))
    llvm.build_llvm(
        tmp_path,
        tmp_path / "build",
        target=None,
        skip_configure=True,
        reduced=True,
        install=True,
        install_dir=tmp_path / "install",
    )
    assert "install-count" not in seen[0] and "install-not" not in seen[0]


def test_report_uses_latest_test_attempt():
    from seal5.backends.report.test_results.writer import latest_test_metrics

    old = {"passed": [], "failing": ["old-failure"]}
    new = {"passed": ["new-success"], "failing": []}
    assert latest_test_metrics([{"test": old}, {"build": {}}, {"test": new}]) is new
    assert latest_test_metrics([{"build": {}}]) is None


def test_unsupported_is_recorded_without_failure(tmp_path, monkeypatch):
    source = tmp_path / "disabled.ll"
    source.touch()
    monkeypatch.setattr(llvm.utils, "exec_getout", lambda *a, **kw: "UNSUPPORTED: LLVM :: disabled.ll (1 of 1)\n")
    skipped = []
    assert llvm.test_llvm(tmp_path, tmp_path, [str(source)], unsupported_tests=skipped) == ([], [])
    assert skipped == ["disabled.ll"]


def test_extended_lit_statuses_are_not_confused_with_pass_fail(tmp_path, monkeypatch):
    source = tmp_path / "suite"
    source.touch()
    statuses = ["PASS", "XFAIL", "XPASS", "FAIL", "UNRESOLVED", "TIMEOUT", "FLAKYPASS"]
    output = "\n".join(f"{s}: Custom :: {s}.ll ({i+1} of 7)" for i, s in enumerate(statuses))
    monkeypatch.setattr(llvm.utils, "exec_getout", lambda *a, **kw: output)
    passed, failed = llvm.test_llvm(tmp_path, tmp_path, [str(source)])
    assert passed == ["PASS.ll", "XFAIL.ll", "FLAKYPASS.ll"]
    assert failed == ["XPASS.ll", "FAIL.ll", "UNRESOLVED.ll", "TIMEOUT.ll"]


def test_lit_uses_current_python_despite_broken_shebang(tmp_path):
    build = tmp_path / "build"
    (build / "bin").mkdir(parents=True)
    launcher = build / "bin/llvm-lit"
    launcher.write_text(
        "#!/nonexistent/bundled/python\n"
        "import xml.sax.saxutils\n"
        "print('PASS: LLVM :: example.ll (1 of 1)')\n"
    )
    launcher.chmod(0o755)
    source = tmp_path / "example.ll"
    source.touch()
    assert llvm.test_llvm(tmp_path, build, [str(source)]) == (["example.ll"], [])


def test_cmake_python_defaults_to_current_interpreter_and_respects_override(tmp_path, monkeypatch):
    import sys

    seen = []
    monkeypatch.setattr(llvm.utils, "cmake", lambda *args, **kwargs: seen.append(args))
    monkeypatch.setattr(llvm.utils, "make", lambda *args, **kwargs: None)
    for options, expected in (({}, sys.executable), ({"Python3_EXECUTABLE": "/custom/python"}, "/custom/python")):
        llvm.build_llvm(tmp_path, tmp_path / "build", cmake_options=options)
        assert f"-DPython3_EXECUTABLE={expected}" in seen[-1]
    assert options == {"Python3_EXECUTABLE": "/custom/python"}
