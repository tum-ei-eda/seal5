#!/usr/bin/env python3
"""Stream bounded Linux runner diagnostics while preserving demo exit status."""

import argparse
import datetime
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import tempfile


def command_output(command, tail=False):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5)
        output = result.stdout + result.stderr
        return {"exit": result.returncode, "output": output[-16000:] if tail else output[:16000]}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": str(exc)}


def cgroup_stats():
    roots = [Path("/sys/fs/cgroup")]
    try:
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            if line.startswith("0::"):
                relative = line[3:].lstrip("/")
                if ".." not in Path(relative).parts:
                    root = Path("/sys/fs/cgroup") / relative
                    while root not in roots and root.is_relative_to("/sys/fs/cgroup"):
                        roots.append(root)
                        root = root.parent
    except OSError:
        pass
    values = {}
    for root in roots:
        for name in (
            "memory.current",
            "memory.peak",
            "memory.max",
            "memory.events",
            "memory.swap.current",
            "memory.swap.max",
            "cpu.max",
            "cpu.stat",
        ):
            path = root / name
            try:
                values[str(path)] = path.read_text().strip()
            except OSError:
                pass
    return values


class ResourceSummary:
    """Host-wide CPU utilization between samples; peaks are observed samples."""

    def __init__(self):
        self.previous_cpu = None
        self.peaks = {}

    def sample(self):
        values = {}
        try:
            # guest/guest_nice are already included in user/nice.
            counters = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
            total, idle = sum(counters), counters[3] + counters[4]
            if self.previous_cpu is not None:
                delta = total - self.previous_cpu[0]
                if delta > 0:
                    values["cpu_percent"] = 100 * (1 - (idle - self.previous_cpu[1]) / delta)
            self.previous_cpu = (total, idle)
        except (OSError, ValueError, IndexError):
            pass
        try:
            memory = {
                line.split(":")[0]: int(line.split()[1]) * 1024
                for line in Path("/proc/meminfo").read_text().splitlines()
            }
            values["ram_used_bytes"] = memory["MemTotal"] - memory["MemAvailable"]
            values["ram_total_bytes"] = memory["MemTotal"]
        except (OSError, ValueError, KeyError, IndexError):
            pass
        try:
            values["load_1m"] = os.getloadavg()[0]
        except OSError:
            pass
        for key in ("cpu_percent", "ram_used_bytes", "load_1m"):
            if key in values:
                self.peaks[key] = max(values[key], self.peaks.get(key, 0))
                values[key + "_peak"] = self.peaks[key]
        return values


def compact_record(record):
    event = record["event"]
    prefix = "[seal5.runner] " + record["time"][11:19] + " | "
    if event.endswith("resources"):
        metrics = record["summary"]
        cpu = metrics.get("cpu_percent")
        parts = [
            "host CPU warming up" if cpu is None else f"host CPU {cpu:.1f}% (peak {metrics['cpu_percent_peak']:.1f}%)"
        ]
        if "load_1m" in metrics:
            parts.append(f"load1 {metrics['load_1m']:.2f} (peak {metrics['load_1m_peak']:.2f})")
        if "ram_used_bytes" in metrics:
            gib = 1024**3
            parts.append(
                f"RAM {metrics['ram_used_bytes'] / gib:.2f}/{metrics['ram_total_bytes'] / gib:.2f} GiB "
                f"(peak {metrics['ram_used_bytes_peak'] / gib:.2f})"
            )
        return prefix + " | ".join(parts)
    if event == "build-progress":
        progress = record["build"]
        parts = ["LLVM " + progress["state"], progress["target"]]
        if "completed" in progress:
            parts.append(f"{progress['completed']}/{progress['total']} steps ({progress['percent']:.1f}%)")
        elif "percent" in progress:
            parts.append(f"{progress['percent']:.0f}%")
        else:
            parts.append("waiting for build progress")
        if "percent" in progress:
            filled = int(max(0, min(100, progress["percent"])) / 5)
            parts.append("[" + "#" * filled + "-" * (20 - filled) + "]")
        return prefix + " | ".join(parts)
    if event == "start":
        return prefix + f"started PID {record['pid']}"
    if event == "exit":
        return prefix + f"exit {record['child_returncode']}"
    return prefix + event + " | " + ", ".join(record.get("signals", []))


def console_mode(display, color, stream, environ):
    """Use terminal styling automatically; keep redirected output compact."""
    terminal = stream.isatty() and environ.get("TERM") != "dumb"
    mode = ("rich" if terminal else "compact") if display == "auto" else display
    colored = color == "always" or (color == "auto" and terminal and "NO_COLOR" not in environ)
    return mode, colored and mode == "rich"


def rich_record(record, colored):
    text = compact_record(record)
    if record["event"].endswith("resources"):
        metrics = record["summary"]
        bars = []
        for label, value in (
            ("CPU", metrics.get("cpu_percent")),
            (
                "RAM",
                (
                    100 * metrics["ram_used_bytes"] / metrics["ram_total_bytes"]
                    if metrics.get("ram_total_bytes")
                    else None
                ),
            ),
        ):
            if value is not None:
                filled = int(max(0, min(100, value)) / 5)
                bars.append(label + " [" + "#" * filled + "-" * (20 - filled) + "]")
        if bars:
            text += " | " + " ".join(bars)
    if not colored:
        return text
    failed = record.get("child_returncode", 0) != 0 or record.get("build", {}).get("state") == "failed"
    color = "31" if failed else "36" if record["event"].endswith("resources") else "32"
    return "\033[1;" + color + "m" + text + "\033[0m"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=float, default=60)
    parser.add_argument("--output", default="/tmp/seal5-demo-diagnostics.jsonl")
    parser.add_argument(
        "--display",
        choices=("auto", "json", "compact", "rich"),
        default="auto",
        help="Console format; full diagnostics are always retained in JSONL",
    )
    parser.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    parser.add_argument("--build-progress", action="store_true", help="Show quiet LLVM build progress")
    parser.add_argument("--progress-interval", type=float, default=5, help="Build progress polling interval")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or args.interval <= 0 or args.progress_interval <= 0:
        parser.error("a command and a positive interval are required")
    display, colored = console_mode(args.display, args.color, sys.stdout, os.environ)
    summary = ResourceSummary()
    summary.sample()
    progress_directory = tempfile.TemporaryDirectory(prefix="seal5-monitor-") if args.build_progress else None
    progress_path = Path(progress_directory.name) / "build.json" if progress_directory else None
    environment = os.environ.copy()
    if progress_path:
        environment["SEAL5_BUILD_PROGRESS_FILE"] = str(progress_path)
    received = []
    child = None

    def emit(event, **data):
        record = dict(time=datetime.datetime.now(datetime.timezone.utc).isoformat(), event=event, **data)
        line = json.dumps(record)
        rendered = "[seal5.runner] " + line
        if display == "compact":
            rendered = compact_record(record)
        elif display == "rich":
            rendered = rich_record(record, colored)
        print(rendered, flush=True)
        try:
            with open(args.output, "a", encoding="utf-8") as stream:
                stream.write(line + "\n")
                stream.flush()
        except OSError as exc:
            print("[seal5.runner] diagnostic file unavailable: " + str(exc), flush=True)

    def handle_signal(number, _frame):
        received.append(number)
        if child is not None and child.poll() is None:
            try:
                os.killpg(child.pid, number)
            except ProcessLookupError:
                pass

    def snapshot(event):
        emit(
            event,
            summary=summary.sample(),
            memory=command_output(["free", "-b"]),
            disk=command_output(["df", "-B1", "/tmp", "."]),
            inodes=command_output(["df", "-i", "/tmp"]),
            processes=command_output(["ps", "-eo", "pid,ppid,stat,etimes,pcpu,rss,comm", "--sort=-rss"]).get(
                "output", "Process snapshot unavailable"
            )[:5000],
            cgroup=cgroup_stats(),
            pressure={p.name: command_output(["cat", str(p)]) for p in Path("/proc/pressure").glob("*")},
        )

    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, handle_signal)
    child = subprocess.Popen(command, start_new_session=True, env=environment)
    emit("start", pid=child.pid, interval_seconds=args.interval)
    deadline = 0
    reported = 0
    progress_deadline = 0
    previous_progress = None

    def report_progress():
        nonlocal previous_progress
        if progress_path is not None:
            try:
                progress = json.loads(progress_path.read_text())
            except (OSError, ValueError):
                return
            if progress != previous_progress:
                emit("build-progress", build=progress)
                previous_progress = progress

    while True:
        if len(received) > reported:
            emit("signal", signals=[signal.Signals(n).name for n in received[reported:]])
            reported = len(received)
            snapshot("signal-resources")
        if time.monotonic() >= progress_deadline:
            report_progress()
            progress_deadline = time.monotonic() + args.progress_interval
        status = child.poll()
        if status is not None:
            break
        if time.monotonic() >= deadline:
            snapshot("resources")
            deadline = time.monotonic() + args.interval
        time.sleep(0.2)
    report_progress()
    snapshot("final-resources")
    emit(
        "exit",
        child_returncode=status,
        received_signals=received,
        kernel=command_output(["sudo", "-n", "dmesg", "--ctime", "--level=emerg,alert,crit,err,warn"], tail=True),
    )
    if progress_directory:
        progress_directory.cleanup()
    return 128 - status if status < 0 else status


if __name__ == "__main__":
    raise SystemExit(main())
