"""The diagnostic supervisor must preserve failures and forward cancellation."""

import json
from pathlib import Path
import signal
import subprocess
import sys
import time

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "monitor_demo.py"


def test_exit_status(tmp_path):
    output = tmp_path / "events.jsonl"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--output", str(output), "--", sys.executable, "-c", "raise SystemExit(7)"],
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 7
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert records[-1]["child_returncode"] == 7
    assert records[-1]["event"] == "exit"


def test_sigterm_forwarding(tmp_path):
    output = tmp_path / "events.jsonl"
    with (tmp_path / "console.log").open("w") as stream:
        process = subprocess.Popen(
            [
                sys.executable,
                str(SCRIPT),
                "--output",
                str(output),
                "--interval",
                "0.2",
                "--",
                sys.executable,
                "-c",
                "import time; time.sleep(60)",
            ],
            stdout=stream,
            stderr=stream,
        )
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if output.exists() and '"event": "resources"' in output.read_text():
                    break
                time.sleep(0.1)
            else:
                raise AssertionError("No resource heartbeat received")
            process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=30) == 143
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert records[-1]["child_returncode"] == -signal.SIGTERM
    assert records[-1]["received_signals"] == [signal.SIGTERM]


def test_compact_progress_preserves_json_and_failure(tmp_path):
    output = tmp_path / "events.jsonl"
    code = (
        "import json, os; from pathlib import Path; "
        "Path(os.environ['SEAL5_BUILD_PROGRESS_FILE']).write_text(json.dumps("
        "{'state': 'building', 'target': 'llc', 'completed': 3, 'total': 4, 'percent': 75})); "
        "raise SystemExit(7)"
    )
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--display",
            "compact",
            "--build-progress",
            "--output",
            str(output),
            "--",
            sys.executable,
            "-c",
            code,
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 7
    assert "3/4 steps (75.0%)" in result.stdout
    assert "[###############-----]" in result.stdout
    assert "host CPU" in result.stdout
    assert '"memory"' not in result.stdout
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert any("memory" in record and "summary" in record for record in records)
    assert records[-1]["child_returncode"] == 7


def test_build_progress_records_actual_output(tmp_path, monkeypatch):
    from seal5.tools.llvm import _build_progress

    progress = tmp_path / "build.json"
    monkeypatch.setenv("SEAL5_BUILD_PROGRESS_FILE", str(progress))
    with _build_progress("llc", False) as report:
        report("[2/5] Building CXX object foo.o")
        assert json.loads(progress.read_text())["percent"] == 40
        report("Unrelated compiler message")
        assert json.loads(progress.read_text())["completed"] == 2
    assert json.loads(progress.read_text())["state"] == "finished"
    # Each invocation resets progress, including a no-work build.
    with _build_progress("clang", False):
        assert "percent" not in json.loads(progress.read_text())
    with _build_progress("all", False) as report:
        report("[ 27%] Building CXX object foo.o")
        assert json.loads(progress.read_text())["percent"] == 27
        assert "completed" not in json.loads(progress.read_text())


def test_build_progress_failure_and_unwritable_file(tmp_path, monkeypatch):
    import pytest
    from seal5.tools.llvm import _build_progress

    progress = tmp_path / "build.json"
    monkeypatch.setenv("SEAL5_BUILD_PROGRESS_FILE", str(progress))
    with pytest.raises(RuntimeError), _build_progress("llc", False):
        raise RuntimeError("failed build")
    assert json.loads(progress.read_text())["state"] == "failed"
    monkeypatch.setenv("SEAL5_BUILD_PROGRESS_FILE", str(tmp_path / "missing" / "build.json"))
    with _build_progress("llc", False) as report:
        report("[1/2] Building CXX object foo.o")


def test_resource_summary_samples_host_cpu_and_peaks(monkeypatch):
    import runpy

    module = runpy.run_path(str(SCRIPT))
    readings = iter(["cpu 10 0 0 90 0 0 0 0", "cpu 60 0 0 140 0 0 0 0", "cpu 70 0 0 230 0 0 0 0"])

    def read(path, *args, **kwargs):
        if str(path) == "/proc/stat":
            return next(readings)
        assert str(path) == "/proc/meminfo"
        return "MemTotal: 1000 kB\nMemAvailable: 600 kB"

    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr(module["os"], "getloadavg", lambda: (2.5, 2, 1))
    summary = module["ResourceSummary"]()
    assert "cpu_percent" not in summary.sample()
    assert summary.sample()["cpu_percent"] == 50
    final = summary.sample()
    assert round(final["cpu_percent"]) == 10
    assert final["cpu_percent_peak"] == 50
    assert final["ram_used_bytes"] == 400 * 1024
    assert final["load_1m_peak"] == 2.5


def test_automatic_terminal_display_and_color():
    import runpy
    from types import SimpleNamespace

    monitor = runpy.run_path(str(SCRIPT))
    mode = monitor["console_mode"]
    tty = SimpleNamespace(isatty=lambda: True)
    pipe = SimpleNamespace(isatty=lambda: False)
    assert mode("auto", "auto", tty, {}) == ("rich", True)
    assert mode("auto", "auto", pipe, {}) == ("compact", False)
    assert mode("auto", "auto", tty, {"TERM": "dumb"}) == ("compact", False)
    assert mode("auto", "auto", tty, {"NO_COLOR": ""}) == ("rich", False)
    assert mode("compact", "always", tty, {}) == ("compact", False)
    assert mode("rich", "always", pipe, {}) == ("rich", True)
    assert mode("rich", "never", tty, {}) == ("rich", False)
    record = {"time": "2026-12-16T12:00:00", "event": "exit", "child_returncode": 7}
    assert "\033[1;31m" in monitor["rich_record"](record, True)
    assert "\033" not in monitor["rich_record"](record, False)
