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
    assert passed == ["FLAKYPASS.ll", "PASS.ll", "XFAIL.ll"]
    assert failed == ["FAIL.ll", "TIMEOUT.ll", "UNRESOLVED.ll", "XPASS.ll"]


def test_lit_uses_current_python_despite_broken_shebang(tmp_path):
    build = tmp_path / "build"
    (build / "bin").mkdir(parents=True)
    launcher = build / "bin/llvm-lit"
    launcher.write_text(
        "#!/nonexistent/bundled/python\n" "import xml.sax.saxutils\n" "print('PASS: LLVM :: example.ll (1 of 1)')\n"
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


def test_progress_preserves_results(tmp_path, monkeypatch, capsys):
    source = tmp_path / "example.ll"
    source.touch()
    output = "PASS: LLVM :: good.ll (1 of 2)\nFAIL: LLVM :: bad.ll (2 of 2)\n"

    def execute(*args, **kwargs):
        for line in output.splitlines():
            kwargs["print_func"](line)
        return output

    monkeypatch.setattr(llvm.utils, "python", execute)
    for mode in ("tqdm", "rich"):
        assert llvm.test_llvm(tmp_path, tmp_path, [str(source)], progress=mode) == (["good.ll"], ["bad.ll"])
        captured = capsys.readouterr()
        assert "bad.ll" in captured.out + captured.err


def test_progress_closes_on_lit_startup_error(tmp_path, monkeypatch):
    import pytest
    import tqdm

    bars = []
    real_tqdm = tqdm.tqdm

    def create_bar(*args, **kwargs):
        bar = real_tqdm(*args, **kwargs)
        bars.append(bar)
        return bar

    monkeypatch.setattr(tqdm, "tqdm", create_bar)
    monkeypatch.setattr(llvm.utils, "python", lambda *a, **kw: "Traceback: broken lit")
    source = tmp_path / "example.ll"
    source.touch()
    with pytest.raises(RuntimeError, match="no PASS/FAIL results"):
        llvm.test_llvm(tmp_path, tmp_path, [str(source)], progress="tqdm")
    assert bars[0].n == 0
    assert bars[0].disable  # tqdm.close() marks the display closed.


def test_test_cli_progress_accepts_bare_flag_and_preserves_global_option():
    import argparse
    from seal5.cli.common import add_common_options
    from seal5.cli.test import get_parser

    parser = argparse.ArgumentParser()
    add_common_options(parser)
    get_parser(parser.add_subparsers())
    assert parser.parse_args(["test", "--progress"]).progress == "tqdm"
    assert parser.parse_args(["test", "--progress", "rich"]).progress == "rich"
    assert parser.parse_args(["--progress", "rich", "test"]).progress == "rich"
    assert parser.parse_args(["--progress", "rich", "test", "--progress", "none"]).progress == "none"
    assert parser.parse_args(["test"]).progress is None


def test_parallel_runner_uses_one_lit_invocation_and_counts_discovered_tests(tmp_path, monkeypatch):
    import pytest
    import tqdm

    paths = [tmp_path / "suite", tmp_path / "other.ll"]
    paths[0].mkdir()
    paths[1].touch()
    calls = []
    bars = []
    real_tqdm = tqdm.tqdm

    def create_bar(*args, **kwargs):
        bar = real_tqdm(*args, **kwargs)
        bars.append(bar)
        return bar

    def execute(*args, **kwargs):
        calls.append(args)
        assert args[-2:] == tuple(paths)
        assert kwargs["live"] is True
        output = (
            "PASS: LLVM :: z.ll (1 of 4)\n"
            "FAIL: LLVM :: bad.ll (2 of 4)\n"
            "UNSUPPORTED: LLVM :: skip.ll (3 of 4)\n"
            "PASS: LLVM :: a.ll (4 of 4)\n"
        )
        for line in output.splitlines():
            kwargs["print_func"](line)
        return output

    monkeypatch.setattr(tqdm, "tqdm", create_bar)
    monkeypatch.setattr(llvm.utils, "python", execute)
    for workers in (1, 4):
        skipped = []
        before = len(calls)
        passed, failed = llvm.test_llvm(
            tmp_path, tmp_path, paths, parallel=workers, progress="tqdm", unsupported_tests=skipped
        )
        assert len(calls) == before + 1  # One writer for suite-wide timing caches.
        assert f"--workers={workers}" in calls[-1]
        assert passed == ["a.ll", "z.ll"]
        assert failed == ["bad.ll"]
        assert skipped == ["skip.ll"]
        assert bars[-1].total == 4  # Discovered tests, not the two input paths.
        assert bars[-1].n == 4
        assert bars[-1].disable
    for count in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="positive integer"):
            llvm.test_llvm(tmp_path, tmp_path, paths, parallel=count)


def test_parallel_startup_error_closes_progress(tmp_path, monkeypatch):
    import pytest
    import tqdm

    bars = []
    real_tqdm = tqdm.tqdm

    def create_bar(*args, **kwargs):
        bar = real_tqdm(*args, **kwargs)
        bars.append(bar)
        return bar

    monkeypatch.setattr(tqdm, "tqdm", create_bar)
    monkeypatch.setattr(llvm.utils, "python", lambda *a, **kw: "Traceback: broken lit")
    with pytest.raises(RuntimeError, match="no PASS/FAIL results"):
        llvm.test_llvm(tmp_path, tmp_path, [tmp_path / "test.ll"], parallel=2, progress="tqdm")
    assert bars[0].n == 0
    assert bars[0].disable


def test_parallel_cli_validation_and_forwarding(monkeypatch):
    import argparse
    import pytest
    from seal5.cli import test as cli_test
    from seal5.cli.common import add_common_options

    parser = argparse.ArgumentParser()
    add_common_options(parser)
    cli_test.get_parser(parser.add_subparsers())
    assert parser.parse_args(["test"]).parallel == 1
    assert parser.parse_args(["test", "-j", "3"]).parallel == 3
    for count in ("0", "-2", "no", "1.5"):
        with pytest.raises(SystemExit):
            parser.parse_args(["test", "--parallel", count])
    seen = []

    class Flow:
        def __init__(self, *args, **kwargs):
            pass

        def test(self, **kwargs):
            seen.append(kwargs)

    monkeypatch.setattr(cli_test, "Seal5Flow", Flow)
    cli_test.handle(parser.parse_args(["test", "--parallel", "4", "--progress"]))
    assert seen[0]["parallel"] == 4
