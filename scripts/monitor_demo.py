#!/usr/bin/env python3
"""Stream bounded Linux runner diagnostics while preserving demo exit status."""

import argparse
from collections import deque
from contextlib import nullcontext
import datetime
import json
import math
import os
from pathlib import Path
import signal
import shutil
import stat
import subprocess
import sys
import time
import tempfile
import threading


def command_output(command, tail=False):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=5)
        output = result.stdout + result.stderr
        return {"exit": result.returncode, "output": output[-16000:] if tail else output[:16000]}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": str(exc)}


class CacheStats:
    """Read cache statistics without clearing counters or modifying cached entries."""

    def __init__(self, backend):
        if backend == "auto":
            backend = next((name for name in ("sccache", "ccache") if shutil.which(name)), "auto")
        self.backend = backend
        self.previous = None
        self.hits = self.misses = self.resets = 0

    def sample(self):
        record = {"backend": self.backend}
        command = (
            ["ccache", "--print-stats"]
            if self.backend == "ccache"
            else ["sccache", "--show-stats", "--stats-format", "json"]
        )
        try:
            if self.backend == "auto":
                raise ValueError("neither ccache nor sccache found")
            result = subprocess.run(command, capture_output=True, text=True, timeout=5)
            if result.returncode:
                raise ValueError(f"statistics command exited {result.returncode}")
            if self.backend == "ccache":
                stats = dict(line.split() for line in result.stdout.splitlines() if line.strip())
                hits = int(stats["direct_cache_hit"]) + int(stats["preprocessed_cache_hit"])
                misses = int(stats["cache_miss"])
                epoch = stats.get("stats_zeroed_timestamp")
                size = int(stats["cache_size_kibibyte"]) * 1024 if "cache_size_kibibyte" in stats else None
            else:
                info = json.loads(result.stdout)
                stats = info["stats"]

                def count(value):
                    # adv_counts repeats the same events by compiler: do not sum it.
                    return sum(value["counts"].values()) if isinstance(value, dict) else int(value)

                hits = count(stats["cache_hits"])
                misses = count(stats["cache_misses"])
                epoch = None
                size = info.get("cache_size")
            if hits < 0 or misses < 0:
                raise ValueError("negative counters")
            if self.previous is not None:
                old_hits, old_misses, old_epoch = self.previous
                if hits < old_hits or misses < old_misses or epoch != old_epoch:
                    self.resets += 1
                    # Restart the measurement window rather than invent lost events.
                    self.hits = self.misses = 0
                else:
                    self.hits += hits - old_hits
                    self.misses += misses - old_misses
            self.previous = hits, misses, epoch
            total = self.hits + self.misses
            record.update(
                hits=self.hits,
                misses=self.misses,
                hit_rate_percent=100 * self.hits / total if total else None,
                total_hits=hits,
                total_misses=misses,
                resets=self.resets,
            )
            if size is not None:
                record["size_bytes"] = int(size)
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError) as exc:
            record["error"] = str(exc)[:240]
        return record


def cache_details(cache):
    if "error" in cache:
        return "unavailable: " + cache["error"]
    rate = cache["hit_rate_percent"]
    text = f"{cache['hits']} hits / {cache['misses']} misses"
    text += f" ({rate:.1f}% hit rate)" if rate is not None else " (no activity)"
    if "size_bytes" in cache:
        text += " | size " + format_bytes(cache["size_bytes"])
    if cache["resets"]:
        text += " | counters reset; since latest baseline"
    return text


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


class DiskUsage:
    """Track only requested filesystems, with a baseline per device."""

    def __init__(self, paths):
        self.paths = list(dict.fromkeys(paths))
        self.initial_used = {}

    def sample(self):
        devices = {}
        disks = []
        for path in self.paths:
            try:
                info = path.stat()
                if not stat.S_ISDIR(info.st_mode):
                    raise NotADirectoryError(str(path))
                device = info.st_dev
                if device in devices:
                    devices[device]["paths"].append(str(path))
                    continue
                fs = os.statvfs(path)
            except OSError as exc:
                disks.append({"paths": [str(path)], "error": str(exc)})
                continue
            total = fs.f_blocks * fs.f_frsize
            free = fs.f_bfree * fs.f_frsize
            available = fs.f_bavail * fs.f_frsize
            used = total - free
            baseline = self.initial_used.setdefault(device, used)
            # Like df, exclude blocks reserved for privileged users from the denominator.
            usable = used + available
            disk = {
                "device": device,
                "paths": [str(path)],
                "total_bytes": total,
                "free_bytes": free,
                "available_bytes": available,
                "used_bytes": used,
                "delta_used_bytes": used - baseline,
                "used_percent": 100 * used / usable if usable else None,
                "total_inodes": fs.f_files,
                "available_inodes": fs.f_favail,
            }
            devices[device] = disk
            disks.append(disk)
        return disks


def format_bytes(size):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.0f} B" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024


def disk_details(disk):
    if "error" in disk:
        return "unavailable"
    delta = disk["delta_used_bytes"]
    sign = "+" if delta > 0 else "-" if delta < 0 else ""
    return f"{format_bytes(disk['available_bytes'])} available  Δ used {sign}{format_bytes(abs(delta))}"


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


class BuildTiming:
    """Estimate time left in one LLVM invocation from recent progress samples."""

    WINDOW = 150

    def __init__(self):
        self.samples = deque()
        self.invocation = None
        self.started = None

    def update(self, progress, now):
        invocation = (progress["target"], progress.get("started_at"))
        position = progress.get("completed", progress.get("percent"))
        total = progress.get("total", 100)
        now = progress.get("finished_at", now)
        # A nested Ninja build can print e.g. [3/25] in the middle of [2085/4411].
        # Its entire target count is smaller than the work already completed.
        if (
            self.invocation == invocation
            and progress["state"] == "building"
            and "total" in progress
            and self.samples
            and total < self.samples[-1][1]
        ):
            return None
        # Older logs have no invocation timestamp. Detect a restart from the counters.
        if self.invocation != invocation or (
            self.samples and (position is None or position < self.samples[-1][1] or now < self.samples[-1][0])
        ):
            self.samples.clear()
            self.started = progress.get("started_at", now)
        self.invocation = invocation if progress["state"] == "building" else None
        elapsed = max(0, now - self.started)
        result = dict(progress, elapsed_seconds=elapsed, eta_seconds=None)
        if position is not None:
            if not self.samples and "started_at" in progress and elapsed > 0:
                self.samples.append((self.started, 0))
            self.samples.append((now, position))
            while self.samples[0][0] < now - self.WINDOW:
                self.samples.popleft()
            start, initial = self.samples[0]
            if now > start and position > initial:
                rate = (position - initial) / (now - start)
                result["steps_per_second" if "completed" in progress else "percent_per_second"] = rate
                if progress["state"] == "building":
                    result["eta_seconds"] = math.ceil(max(0, total - position) / rate)
        if progress["state"] == "finished":
            result["eta_seconds"] = 0
        return result


def duration(seconds):
    hours, seconds = divmod(int(seconds), 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


def timing_fields(build):
    if "elapsed_seconds" not in build:
        return []
    fields = [f"Elapsed {duration(build['elapsed_seconds'])}"]
    if build["state"] == "building":
        eta = build.get("eta_seconds")
        fields.append(f"ETA ~{duration(eta)}" if eta is not None else "ETA --:--:--")
    if "steps_per_second" in build:
        fields.append(f"{build['steps_per_second']:.2f} steps/s")
    elif "percent_per_second" in build:
        fields.append(f"{build['percent_per_second']:.2f}%/s")
    return fields


def pass_label(activity):
    models = ", ".join(activity.get("models", []))
    return f"{activity['name']} ({models})" if models else activity["name"]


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
        for disk in record.get("disks", []):
            percent = disk.get("used_percent")
            usage = f"{percent:.1f}% used " if percent is not None else ""
            parts.append(f"disk {disk['paths'][0]} {usage}{disk_details(disk)}")
        if "cache" in record:
            parts.append(record["cache"]["backend"] + " " + cache_details(record["cache"]))
        return prefix + " | ".join(parts)
    if event == "stage-progress":
        stage = record["stage"]
        parts = [f"Seal5 {stage['name']} {stage['state']}"]
        if stage.get("detail"):
            parts.append(stage["detail"])
        if stage.get("passes"):
            parts.append("pass " + " / ".join(map(pass_label, stage["passes"])))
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
        parts.extend(timing_fields(progress))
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
    if mode == "live" and not terminal:
        mode = "compact"
    colored = color == "always" or (color == "auto" and terminal and "NO_COLOR" not in environ)
    return mode, colored and mode in ("rich", "live")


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
            *((disk["paths"][0], disk.get("used_percent")) for disk in record.get("disks", [])),
        ):
            if value is not None:
                filled = int(max(0, min(100, value)) / 5)
                bars.append(label + " [" + "#" * filled + "-" * (20 - filled) + "]")
        if bars:
            text += " | " + " ".join(bars)
    if not colored:
        return text
    failed = record.get("child_returncode", 0) != 0 or any(
        record.get(key, {}).get("state") == "failed" for key in ("build", "stage")
    )
    color = "31" if failed else "36" if record["event"].endswith("resources") else "32"
    return "\033[1;" + color + "m" + text + "\033[0m"


class Dashboard:
    """Keep the latest LLVM and host samples together between independent polls."""

    def __init__(self, colored):
        from rich.console import Console
        from rich.live import Live

        self.console = Console(color_system="auto" if colored else None, no_color=not colored)
        self.live = Live(console=self.console, auto_refresh=False, redirect_stdout=False, redirect_stderr=False)
        self.stage = None
        self.build = None
        self.host = None

    def show(self, record):
        from rich.console import Group
        from rich.text import Text

        event = record["event"]
        if event == "stage-progress":
            self.stage = record
        elif event == "build-progress":
            self.build = record
        elif event.endswith("resources"):
            self.host = record
        else:
            style = "bold red" if record.get("child_returncode") else "bold green"
            self.console.print(Text(compact_record(record), style=style))
            return

        panels = []
        if self.stage:
            panels.append(self.stage_panel())
        if self.build:
            panels.append(self.build_panel())
        if self.host:
            panels.append(self.host_panel())
            if self.host.get("disks"):
                panels.append(self.storage_panel())
        if self.host and "cache" in self.host:
            from rich.text import Text

            cache = self.host["cache"]
            panels.append(
                self.panel(
                    self.host["time"],
                    "Compiler cache (since baseline)",
                    "green",
                    [(cache["backend"], cache.get("hit_rate_percent"), Text(cache_details(cache)), "green")],
                )
            )
        self.live.update(Group(*panels), refresh=True)

    def stage_panel(self):
        from rich.panel import Panel
        from rich.text import Text

        stage = self.stage["stage"]
        style = {"failed": "red", "finished": "green"}.get(stage["state"], "magenta")
        heading = Text.assemble(("Seal5 flow", f"bold {style}"), (f"  {self.stage['time'][11:19]} UTC", "dim"))
        body = Text.assemble((stage["name"], "bold"), (f"  {stage['state']}", style))
        if stage.get("detail"):
            body.append("  " + stage["detail"], style="cyan")
        for activity in stage.get("passes", []):
            body.append("\nPass  ", style="dim")
            body.append(pass_label(activity), style="bold cyan")
        return Panel(body, title=heading, title_align="left", border_style=style, width=min(self.console.width, 112))

    def panel(self, timestamp, title, style, rows, footer=None):
        from rich.console import Group
        from rich.panel import Panel
        from rich.progress_bar import ProgressBar
        from rich.table import Table
        from rich.text import Text

        width = min(self.console.width, 112)
        table = Table.grid(padding=(0, 1), expand=True)
        table.add_column(no_wrap=True)
        table.add_column(ratio=1, min_width=5)
        table.add_column(justify="right", no_wrap=True)
        if width >= 68:
            table.add_column()
        for label, value, details, color in rows:
            name = Text(label, style=f"bold {color}")
            if value is None:
                table.add_row(name, details)
                continue
            bar = ProgressBar(total=100, completed=value, complete_style=color, finished_style=color)
            cells = [name, bar, Text(f"{value:.1f}%", style="bold")]
            if width >= 68:
                table.add_row(*cells, details)
            else:
                table.add_row(*cells)
                table.add_row("", details)
        heading = Text.assemble((title, f"bold {style}"), (f"  {timestamp[11:19]} UTC", "dim"))
        content = Group(table, footer) if footer else table
        return Panel(content, title=heading, title_align="left", border_style=style, width=width)

    def build_panel(self):
        from rich.text import Text

        build = self.build["build"]
        style = {"failed": "red", "finished": "green"}.get(build["state"], "bright_blue")
        details = Text(build["target"], style="bold")
        if "completed" in build:
            details.append(f"  {build['completed']}/{build['total']} steps", style="default")
        elif "percent" not in build and build["state"] == "building":
            details.append("  waiting for progress", style="dim")
        rows = [(build["state"].capitalize(), build.get("percent"), details, style)]
        timing = Text()
        for field in timing_fields(build):
            if timing:
                timing.append("   ")
            timing.append(field, style="bold yellow" if field.startswith("ETA") else "cyan")
        return self.panel(self.build["time"], "LLVM build", style, rows, timing)

    def host_panel(self):
        from rich.text import Text

        metrics = self.host["summary"]
        cpu = metrics.get("cpu_percent")
        details = "warming up" if cpu is None else f"peak {metrics['cpu_percent_peak']:.1f}%"
        rows = [("CPU", cpu, Text(details, style="dim"), "cyan")]
        if metrics.get("ram_total_bytes"):
            total = metrics["ram_total_bytes"]
            used = metrics["ram_used_bytes"]
            gib = 1024**3
            details = Text(f"{used / gib:.1f}/{total / gib:.1f} GiB")
            details.append(f"  peak {metrics['ram_used_bytes_peak'] / gib:.1f} GiB", style="dim")
            rows.append(("RAM", 100 * used / total, details, "magenta"))
        if "load_1m" in metrics:
            details = Text(f"{metrics['load_1m']:.2f}", style="bold")
            details.append(f"  peak {metrics['load_1m_peak']:.2f}", style="dim")
            rows.append(("Load 1m", None, details, "yellow"))
        return self.panel(self.host["time"], "Host resources", "cyan", rows)

    def storage_panel(self):
        from rich.text import Text

        rows = []
        limit = min(24, max(8, self.console.width // 5))
        for disk in self.host["disks"]:
            label = disk["paths"][0]
            extra = len(disk["paths"]) - 1
            suffix = f" +{extra}" if extra else ""
            if len(label) + len(suffix) > limit:
                label = "…" + label[1 + len(suffix) - limit :]
            percent = disk.get("used_percent")
            color = "red" if "error" in disk else "yellow"
            rows.append((label + suffix, percent, Text(disk_details(disk)), color))
        timestamp = self.host.get("disk_time", self.host["time"])
        return self.panel(timestamp, "Storage", "yellow", rows)

    def relay(self, stream):
        """Route subprocess lines above the live rows, without interpreting Rich markup."""
        from rich.text import Text

        with stream:
            for line in stream:
                self.console.print(Text.from_ansi(line.decode(errors="replace").rstrip("\r\n")))


def follow(stream, show):
    """Read an existing monitor's JSONL without starting or signalling the build."""
    last = {}
    timing = BuildTiming()
    while True:
        position = stream.tell()
        line = stream.readline()
        if line.endswith("\n"):
            record = json.loads(line)
            event = record["event"]
            if event == "start":
                last.clear()
                timing = BuildTiming()
            elif event == "build-progress" and "elapsed_seconds" not in record["build"]:
                # Replay old logs at their recorded times before coalescing for display.
                timestamp = datetime.datetime.fromisoformat(record["time"].replace("Z", "+00:00"))
                record["build"] = timing.update(record["build"], timestamp.timestamp())
                if record["build"] is None:
                    continue
            last["resources" if event.endswith("resources") else event] = record
            continue
        # A writer may still be appending the last line.
        stream.seek(position)
        for record in last.values():
            show(record)
        if "exit" in last:
            status = last["exit"]["child_returncode"]
            return 128 - status if status < 0 else status
        last.clear()
        time.sleep(0.2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=float, default=60)
    parser.add_argument("--output", default="/tmp/seal5-demo-diagnostics.jsonl")
    parser.add_argument(
        "--display",
        choices=("auto", "json", "compact", "rich", "live"),
        default="auto",
        help="Console format; full diagnostics are always retained in JSONL",
    )
    parser.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    parser.add_argument("--follow", type=Path, help="View an existing monitor JSONL file instead of starting a command")
    parser.add_argument(
        "--disk-path",
        action="append",
        type=Path,
        default=[],
        metavar="DIR",
        help="Track space and change in used bytes on the filesystem containing DIR (repeatable)",
    )
    parser.add_argument(
        "--cache-stats",
        choices=("off", "auto", "ccache", "sccache"),
        default="off",
        help="Monitor compiler cache counters (auto prefers sccache); never clears statistics",
    )
    parser.add_argument("--build-progress", action="store_true", help="Show quiet LLVM build progress")
    parser.add_argument("--stage-progress", action="store_true", help="Show Seal5 stages and active passes")
    parser.add_argument("--progress-interval", type=float, default=5, help="Build progress polling interval")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if bool(command) == bool(args.follow) or args.interval <= 0 or args.progress_interval <= 0:
        parser.error("provide either a command or --follow FILE and positive intervals")
    if args.follow and args.display == "auto":
        args.display = "live"
    display, colored = console_mode(args.display, args.color, sys.stdout, os.environ)
    dashboard = None
    if display == "live":
        try:
            dashboard = Dashboard(colored)
        except ImportError:
            parser.error("live display requires Rich (python -m pip install rich)")

    disks = DiskUsage(args.disk_path)
    if args.disk_path:
        disks.sample()  # Capture the baseline before launching the command or reading the log.

    def show(record):
        if args.follow and args.disk_path and record["event"].endswith("resources"):
            record = dict(
                record, disks=disks.sample(), disk_time=datetime.datetime.now(datetime.timezone.utc).isoformat()
            )
        if dashboard:
            dashboard.show(record)
        elif display == "compact":
            print(compact_record(record), flush=True)
        elif display == "rich":
            print(rich_record(record, colored), flush=True)
        else:
            print("[seal5.runner] " + json.dumps(record), flush=True)

    with dashboard.live if dashboard else nullcontext():
        if args.follow:
            try:
                with args.follow.open(encoding="utf-8") as stream:
                    return follow(stream, show)
            except KeyboardInterrupt:
                return 130
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
        return supervise(args, command, show, dashboard, disks)


def supervise(args, command, show, dashboard, disks):
    summary = ResourceSummary()
    summary.sample()
    cache = CacheStats(args.cache_stats) if args.cache_stats != "off" else None
    if cache:
        cache.sample()  # Baseline before launching the child.
    progress_directory = None
    if args.build_progress or args.stage_progress:
        progress_directory = tempfile.TemporaryDirectory(prefix="seal5-monitor-")
    progress_path = Path(progress_directory.name) / "build.json" if args.build_progress else None
    environment = os.environ.copy()
    if progress_path:
        environment["SEAL5_BUILD_PROGRESS_FILE"] = str(progress_path)
    stages = None
    if args.stage_progress:
        stage_path = Path(progress_directory.name) / "stages.jsonl"
        environment["SEAL5_STAGE_PROGRESS_FILE"] = str(stage_path)
        stages = stage_path.open("w+", encoding="utf-8")
    received = []
    child = None

    def emit(event, **data):
        record = dict(time=datetime.datetime.now(datetime.timezone.utc).isoformat(), event=event, **data)
        show(record)
        try:
            with open(args.output, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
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
        storage = {"disks": disks.sample()} if args.disk_path else {}
        if cache:
            storage["cache"] = cache.sample()
        emit(
            event,
            summary=summary.sample(),
            memory=command_output(["free", "-b"]),
            **storage,
            processes=command_output(["ps", "-eo", "pid,ppid,stat,etimes,pcpu,rss,comm", "--sort=-rss"]).get(
                "output", "Process snapshot unavailable"
            )[:5000],
            cgroup=cgroup_stats(),
            pressure={p.name: command_output(["cat", str(p)]) for p in Path("/proc/pressure").glob("*")},
        )

    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, handle_signal)
    pipes = {}
    if dashboard:
        environment.setdefault("PYTHONUNBUFFERED", "1")
        pipes["stdout"] = subprocess.PIPE
        if sys.stderr.isatty():
            pipes["stderr"] = subprocess.STDOUT
    child = subprocess.Popen(command, start_new_session=True, env=environment, **pipes)
    emit("start", pid=child.pid, interval_seconds=args.interval)
    if dashboard:
        relay = threading.Thread(target=dashboard.relay, args=(child.stdout,), daemon=True)
        relay.start()
    deadline = 0
    reported = 0
    progress_deadline = 0
    previous_progress = None
    timing = BuildTiming()

    def report_progress():
        nonlocal previous_progress
        if progress_path is not None:
            try:
                progress = json.loads(progress_path.read_text())
            except (OSError, ValueError):
                return
            if progress != previous_progress:
                build = timing.update(progress, time.time())
                if build is not None:
                    emit("build-progress", build=build)
                previous_progress = progress

    def report_stages():
        # Drain transitions in order, even when a pass took less than one poll.
        if stages is None:
            return
        while True:
            offset = stages.tell()
            line = stages.readline()
            if not line.endswith("\n"):
                stages.seek(offset)
                return
            try:
                stage = json.loads(line)
            except ValueError:
                continue
            emit("stage-progress", stage=stage)

    while True:
        report_stages()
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
    if dashboard:
        relay.join(timeout=2)
    report_stages()
    if stages is not None:
        stages.close()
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
