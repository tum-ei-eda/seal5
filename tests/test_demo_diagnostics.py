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
    assert not any(record["event"] == "stage-progress" for record in records)
    assert all(not {"disk", "inodes", "disks", "cache"}.intersection(record) for record in records)
    assert b"available" not in result.stdout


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
        "import json, os, time; from pathlib import Path; "
        "Path(os.environ['SEAL5_BUILD_PROGRESS_FILE']).write_text(json.dumps("
        "{'state': 'building', 'target': 'llc', 'completed': 3, 'total': 4, 'percent': 75, "
        "'started_at': time.time() - 3})); "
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
    assert "ETA ~" in result.stdout and "steps/s" in result.stdout
    assert "host CPU" in result.stdout
    assert '"memory"' not in result.stdout
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert any("memory" in record and "summary" in record for record in records)
    build = next(record["build"] for record in records if record["event"] == "build-progress")
    assert build["elapsed_seconds"] >= 3
    assert build["steps_per_second"] > 0
    assert build["eta_seconds"] > 0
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
    finished = json.loads(progress.read_text())
    assert finished["state"] == "finished"
    assert finished["started_at"] <= finished["finished_at"]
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


def test_follow_uses_latest_run_and_compact_output_when_redirected(tmp_path):
    output = tmp_path / "events.jsonl"
    records = [
        {"event": "start", "pid": 11},
        {"event": "exit", "child_returncode": 0},
        {"event": "start", "pid": 22},
        {"event": "build-progress", "build": {"state": "building", "target": "llc", "percent": 50}},
        {"event": "build-progress", "build": {"state": "finished", "target": "llc", "percent": 100}},
        {"event": "exit", "child_returncode": -signal.SIGTERM},
    ]
    content = "".join(json.dumps(dict(time="2026-12-16T12:00:00", **r)) + "\n" for r in records)
    output.write_text(content)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--display", "live", "--follow", str(output)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 143
    assert "PID 22" in result.stdout and "PID 11" not in result.stdout
    assert "LLVM finished" in result.stdout and "LLVM building" not in result.stdout
    assert "\033" not in result.stdout
    assert output.read_text() == content


def test_follow_waits_for_complete_record(tmp_path, monkeypatch):
    import runpy

    module = runpy.run_path(str(SCRIPT))
    output = tmp_path / "events.jsonl"
    record = {"event": "exit", "child_returncode": 7}
    output.write_text(json.dumps(record)[:-1])

    def complete_record(_delay):
        with output.open("a") as stream:
            stream.write("}\n")

    monkeypatch.setattr(module["time"], "sleep", complete_record)
    seen = []
    with output.open() as stream:
        assert module["follow"](stream, seen.append) == 7
    assert seen == [record]


def test_live_terminal_redraws_panels_and_preserves_child_output(tmp_path):
    import os
    import shlex
    import shutil

    import pytest

    pytest.importorskip("rich")
    if not shutil.which("script"):
        pytest.skip("util-linux script is needed for a pseudo-terminal")
    output = tmp_path / "events.jsonl"
    command = [
        sys.executable,
        str(SCRIPT),
        "--display",
        "live",
        "--stage-progress",
        "--disk-path",
        str(tmp_path),
        "--disk-path",
        str(tmp_path.parent),
        "--build-progress",
        "--progress-interval",
        "0.1",
        "--output",
        str(output),
        "--",
        sys.executable,
        "-c",
        "import json, os, sys, time; from pathlib import Path; "
        "Path(os.environ['SEAL5_STAGE_PROGRESS_FILE']).write_text(json.dumps("
        "{'name': 'generate', 'state': 'running', 'passes': [{'name': 'pattern_gen'}]}) + '\\n'); "
        "Path(os.environ['SEAL5_BUILD_PROGRESS_FILE']).write_text(json.dumps("
        "{'state': 'building', 'target': 'llc', 'completed': 3, 'total': 4, 'percent': 75})); "
        "time.sleep(0.35); print('[bold]compiler stdout[/bold]'); "
        "print('compiler stderr', file=sys.stderr); raise SystemExit(7)",
    ]
    result = subprocess.run(
        ["script", "-qec", shlex.join(command), "/dev/null"],
        env=dict(os.environ, TERM="xterm-256color", COLUMNS="60", LINES="30"),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 7, result.stdout
    assert "LLVM build" in result.stdout and "Host resources" in result.stdout
    assert "Seal5 flow" in result.stdout and "pattern_gen" in result.stdout
    assert "Elapsed" in result.stdout and "ETA" in result.stdout
    assert "Storage" in result.stdout and "Δ used" in result.stdout
    assert "3/4 steps" in result.stdout and "CPU" in result.stdout and "RAM" in result.stdout
    assert "\033[1A" in result.stdout and "\033[?25h" in result.stdout
    assert "[bold]compiler stdout[/bold]" in result.stdout and "compiler stderr" in result.stdout
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert records[-1]["child_returncode"] == 7
    assert any(r.get("build", {}).get("completed") == 3 for r in records)
    disks = next(record["disks"] for record in records if record["event"] == "final-resources")
    assert len(disks) == 1
    assert disks[0]["paths"] == [str(tmp_path), str(tmp_path.parent)]


def test_disk_usage_deduplicates_and_keeps_per_device_baselines(monkeypatch, tmp_path):
    import runpy
    from types import SimpleNamespace

    module = runpy.run_path(str(SCRIPT))
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    other = tmp_path / "other"
    other.mkdir()
    real_stat = Path.stat

    def fake_stat(path):
        if path == other:
            return SimpleNamespace(st_dev=-1, st_mode=0o40755)
        return real_stat(path)

    samples = {tmp_path: iter([50, 40, 55]), other: iter([60, 70, 50])}

    def fake_vfs(path):
        free = next(samples[path])
        return SimpleNamespace(f_blocks=100, f_bfree=free, f_bavail=free - 10, f_frsize=1024, f_files=24, f_favail=20)

    with monkeypatch.context() as m:
        m.setattr(Path, "stat", fake_stat)
        m.setattr(module["os"], "statvfs", fake_vfs)
        usage = module["DiskUsage"]([tmp_path, alias, tmp_path, other])
        first, second = usage.sample()
        assert first["paths"] == [str(tmp_path), str(alias)]
        assert second["paths"] == [str(other)]
        assert first["delta_used_bytes"] == second["delta_used_bytes"] == 0
        assert first["free_bytes"] == 50 * 1024
        assert first["available_bytes"] == 40 * 1024
        assert second["used_percent"] == 100 * 40 / 90
        assert [d["delta_used_bytes"] for d in usage.sample()] == [10240, -10240]
        final = usage.sample()
    assert [d["delta_used_bytes"] for d in final] == [-5120, 10240]
    record = dict(time="2026-12-16T12:00:00", event="resources", summary={}, disks=final)
    compact = module["compact_record"](record)
    assert "Δ used -5.00 KiB" in compact and "Δ used +10.00 KiB" in compact
    assert module["rich_record"](record, False).count("[") == 3  # Prefix and two bars.


def test_missing_disk_path_recovers_without_sampling_a_parent(tmp_path):
    import runpy

    module = runpy.run_path(str(SCRIPT))
    path = tmp_path / "new-build"
    usage = module["DiskUsage"]([path])
    assert "error" in usage.sample()[0]
    path.mkdir()
    assert usage.sample()[0]["delta_used_bytes"] == 0


def test_follow_disk_paths_are_optional_and_read_only(tmp_path):
    output = tmp_path / "existing.jsonl"
    content = "".join(
        json.dumps(dict(time="2026-12-16T12:00:00", **r)) + "\n"
        for r in (
            {"event": "resources", "summary": {}},
            {"event": "exit", "child_returncode": 0},
        )
    )
    output.write_text(content)
    command = [sys.executable, str(SCRIPT), "--follow", str(output)]
    plain = subprocess.check_output(command, text=True, timeout=10)
    assert "Δ used" not in plain
    local = subprocess.check_output(command + ["--disk-path", str(tmp_path)], text=True, timeout=10)
    assert "available" in local and "Δ used" in local
    assert output.read_text() == content


def test_phase_timing_uses_recent_steps_and_resets():
    import runpy

    module = runpy.run_path(str(SCRIPT))
    timing = module["BuildTiming"]()

    def sample(now, done, state="building", **kwargs):
        progress = dict(target="all", state=state, completed=done, total=1000, percent=done / 10, **kwargs)
        return timing.update(progress, now)

    assert sample(0, 0)["eta_seconds"] is None
    assert sample(10, 100)["eta_seconds"] == 90
    assert sample(20, 200)["steps_per_second"] == 10
    current = sample(170, 350)
    assert current["elapsed_seconds"] == 170
    assert current["steps_per_second"] == 1
    assert current["eta_seconds"] == 650
    assert module["timing_fields"](current) == ["Elapsed 00:02:50", "ETA ~00:10:50", "1.00 steps/s"]
    finished = sample(200, 1000, state="finished")
    assert finished["eta_seconds"] == 0
    assert all("ETA" not in field for field in module["timing_fields"](finished))
    assert sample(300, 10)["elapsed_seconds"] == 0
    assert sample(310, 5)["eta_seconds"] is None
    assert sample(320, 15, state="failed")["eta_seconds"] is None


def test_timing_distinguishes_repeated_invocations_between_polls():
    import runpy

    timing = runpy.run_path(str(SCRIPT))["BuildTiming"]()
    progress = dict(target="llc", state="building", completed=20, total=100, percent=20)
    first = timing.update(dict(progress, started_at=90), 100)
    assert first["elapsed_seconds"] == 10
    assert first["steps_per_second"] == 2
    assert first["eta_seconds"] == 40
    second = timing.update(dict(progress, started_at=105), 110)
    assert second["elapsed_seconds"] == 5
    assert second["steps_per_second"] == 4
    final = timing.update(dict(progress, started_at=105, state="failed", finished_at=112), 120)
    assert final["elapsed_seconds"] == 7
    assert final["eta_seconds"] is None


def test_percent_only_timing_and_missing_counters():
    import runpy

    module = runpy.run_path(str(SCRIPT))
    timing = module["BuildTiming"]()
    build = dict(target="llc", state="building")
    waiting = timing.update(build, 10)
    assert waiting["eta_seconds"] is None
    assert timing.update(dict(build, percent=20), 20)["eta_seconds"] is None
    current = timing.update(dict(build, percent=45), 30)
    assert current["eta_seconds"] == 22
    assert current["elapsed_seconds"] == 20
    assert "2.50%/s" in module["timing_fields"](current)
    assert timing.update(dict(build, percent=46), 200)["eta_seconds"] is None
    assert timing.update(dict(build, target="clang"), 210)["elapsed_seconds"] == 0


def test_follow_reconstructs_historical_rate_before_coalescing(tmp_path):
    import runpy

    module = runpy.run_path(str(SCRIPT))
    output = tmp_path / "events.jsonl"
    with output.open("w") as stream:
        for second, done, total in ((0, 200, 1000), (10, 3, 25), (30, 260, 1000)):
            build = dict(target="all", state="building", completed=done, total=total, percent=100 * done / total)
            record = dict(time=f"2026-12-16T12:00:{second:02}Z", event="build-progress", build=build)
            print(json.dumps(record), file=stream)
        print(json.dumps(dict(event="exit", child_returncode=0)), file=stream)
    seen = []
    with output.open() as stream:
        assert module["follow"](stream, seen.append) == 0
    assert len(seen) == 2
    assert "Elapsed 00:00:30 | ETA ~00:06:10 | 2.00 steps/s" in module["compact_record"](seen[0])


def test_stage_progress_tracks_flow_calls_and_skips_filtered_passes(tmp_path):
    output = tmp_path / "events.jsonl"
    code = """
import sys
from pathlib import Path
from seal5.flow import Seal5Flow
from seal5.passes import PassScope, PassType, Seal5Pass

flow = Seal5Flow(Path(sys.argv[1]) / "llvm")
flow.load([])
flow.settings._meta_dir.mkdir(parents=True, exist_ok=True)
flow.passes = [
    Seal5Pass(name, PassType.GENERATE, PassScope.GLOBAL, lambda *args, **kwargs: None)
    for name in ("skip_me", "example")
]
flow.generate(skip=["skip_me"])
"""
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--stage-progress",
            "--output",
            str(output),
            "--",
            sys.executable,
            "-c",
            code,
            str(tmp_path),
        ],
        cwd=SCRIPT.parents[1],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    records = [json.loads(line) for line in output.read_text().splitlines()]
    stages = [r["stage"] for r in records if r["event"] == "stage-progress"]
    assert [(s["name"], s["state"]) for s in stages[:2]] == [("load", "running"), ("load", "finished")]
    assert [p["name"] for s in stages for p in s["passes"]] == ["example"]
    assert stages[-1]["name"] == "generate" and stages[-1]["state"] == "finished"
    assert not stages[-1]["passes"]
    assert "Seal5 generate running | pass example" in result.stdout
    assert not any(r["event"] == "build-progress" for r in records)


def test_nested_stage_progress_in_parallel_models(tmp_path, monkeypatch):
    from threading import Barrier
    from types import SimpleNamespace
    from seal5 import monitoring
    from seal5.passes import PassManager, PassScope, PassType, Seal5Pass
    from seal5.settings import PassesSettings

    path = tmp_path / "stages.jsonl"
    monkeypatch.setenv("SEAL5_STAGE_PROGRESS_FILE", str(path))
    monkeypatch.setenv("SEAL5_PROGRESS", "none")
    barrier = Barrier(2, timeout=10)
    settings = SimpleNamespace(models={}, passes=PassesSettings(skip=[], only=[], overrides={}))

    def handler(_model, **kwargs):
        barrier.wait()

    def nested(model, parent, **kwargs):
        child = Seal5Pass("llvmir_to_gmir", PassType.GENERATE, PassScope.MODEL, handler)
        with PassManager("nested", [child], parent=parent) as manager:
            manager.run([model], settings=settings)

    outer = Seal5Pass("pattern_gen", PassType.GENERATE, PassScope.MODEL, nested)
    with monitoring.stage("generate"), PassManager("generate", [outer], parallel=2) as manager:
        manager.run(["alu", "mac"], settings=settings)
    stages = [json.loads(line) for line in path.read_text().splitlines()]
    concurrent = next(s["passes"] for s in stages if len(s["passes"]) == 3)
    assert concurrent[0]["name"] == "pattern_gen"
    assert sorted(p["models"] for p in concurrent[1:]) == [["alu"], ["mac"]]
    assert stages[-1]["state"] == "finished" and not stages[-1]["passes"]


def test_stage_progress_is_optional_and_preserves_failures(tmp_path, monkeypatch):
    import pytest
    from seal5 import monitoring

    monkeypatch.delenv("SEAL5_STAGE_PROGRESS_FILE", raising=False)
    with monitoring.stage("load"):
        assert monitoring.current_stage() is None
    monkeypatch.setenv("SEAL5_STAGE_PROGRESS_FILE", str(tmp_path))
    with monitoring.stage("setup"):
        monitoring.detail("unwritable")
    output = tmp_path / "stages.jsonl"
    monkeypatch.setenv("SEAL5_STAGE_PROGRESS_FILE", str(output))
    with pytest.raises(RuntimeError, match="bad patch"), monitoring.stage("patch"):
        monitoring.detail("PHASE_2 · example")
        raise RuntimeError("bad patch")
    assert monitoring.current_stage() is None
    failure = json.loads(output.read_text().splitlines()[-1])
    assert failure["detail"] == "PHASE_2 · example" and failure["state"] == "failed"


def test_cache_stats_backends_and_resets(monkeypatch):
    import runpy
    from types import SimpleNamespace

    module = runpy.run_path(str(SCRIPT))
    for backend in ("ccache", "sccache"):
        calls = []
        samples = iter([(100, 40), (106, 42), (1, 0), (3, 1)])

        def run(command, **kwargs):
            calls.append(command)
            assert kwargs["timeout"] == 5
            hits, misses = next(samples)
            if backend == "ccache":
                output = (
                    f"direct_cache_hit\t{hits}\npreprocessed_cache_hit\t0\n"
                    f"cache_miss\t{misses}\ncache_size_kibibyte\t2\n"
                )
            else:
                output = json.dumps(
                    {
                        "stats": {
                            "cache_hits": {"counts": {"C/C++": hits}, "adv_counts": {"clang": hits}},
                            "cache_misses": {"counts": {"C/C++": misses}, "adv_counts": {"clang": misses}},
                        },
                        "cache_size": 2048,
                    }
                )
            return SimpleNamespace(returncode=0, stdout=output)

        monkeypatch.setattr(subprocess, "run", run)
        cache = module["CacheStats"](backend)
        assert cache.sample()["hit_rate_percent"] is None
        record = cache.sample()
        assert (record["hits"], record["misses"], record["hit_rate_percent"]) == (6, 2, 75)
        assert record["size_bytes"] == 2048
        assert "75.0%" in module["cache_details"](record)
        assert cache.sample()["resets"] == 1
        record = cache.sample()
        assert (record["hits"], record["misses"]) == (2, 1)
        assert all("--zero-stats" not in call for call in calls)


def test_cache_stats_failures_are_nonfatal(monkeypatch):
    import runpy
    from types import SimpleNamespace

    module = runpy.run_path(str(SCRIPT))
    for result in (SimpleNamespace(returncode=1, stdout=""), SimpleNamespace(returncode=0, stdout="bad stats")):
        monkeypatch.setattr(subprocess, "run", lambda *a, **kw: result)
        for backend in ("ccache", "sccache"):
            record = module["CacheStats"](backend).sample()
            assert "error" in record
            assert "unavailable" in module["cache_details"](record)

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 5)

    monkeypatch.setattr(subprocess, "run", timeout)
    assert "error" in module["CacheStats"]("sccache").sample()


def test_cache_stats_compact_rendering():
    import runpy

    module = runpy.run_path(str(SCRIPT))
    record = {
        "time": "2026-12-16T00:00:00",
        "event": "resources",
        "summary": {},
        "cache": {"backend": "sccache", "hits": 3, "misses": 1, "hit_rate_percent": 75.0, "resets": 0},
    }
    assert "sccache 3 hits / 1 misses (75.0% hit rate)" in module["compact_record"](record)
