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
