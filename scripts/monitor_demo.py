#!/usr/bin/env python3
"""Stream bounded Linux runner diagnostics while preserving demo exit status."""

import argparse
import datetime
import json
import os
from pathlib import Path
import signal
import subprocess
import time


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=float, default=60)
    parser.add_argument("--output", default="/tmp/seal5-demo-diagnostics.jsonl")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or args.interval <= 0:
        parser.error("a command and a positive interval are required")
    received = []
    child = None

    def emit(event, **data):
        record = dict(time=datetime.datetime.now(datetime.timezone.utc).isoformat(), event=event, **data)
        line = json.dumps(record)
        print("[seal5.runner] " + line, flush=True)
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
    child = subprocess.Popen(command, start_new_session=True)
    emit("start", pid=child.pid, interval_seconds=args.interval)
    deadline = 0
    reported = 0
    while True:
        if len(received) > reported:
            emit("signal", signals=[signal.Signals(n).name for n in received[reported:]])
            reported = len(received)
            snapshot("signal-resources")
        status = child.poll()
        if status is not None:
            break
        if time.monotonic() >= deadline:
            snapshot("resources")
            deadline = time.monotonic() + args.interval
        time.sleep(0.2)
    snapshot("final-resources")
    emit(
        "exit",
        child_returncode=status,
        received_signals=received,
        kernel=command_output(["sudo", "-n", "dmesg", "--ctime", "--level=emerg,alert,crit,err,warn"], tail=True),
    )
    return 128 - status if status < 0 else status


if __name__ == "__main__":
    raise SystemExit(main())
