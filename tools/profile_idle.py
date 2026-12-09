"""Sample an existing Jarvis process tree without launching it or changing its settings."""
import argparse
import json
import math
import os
import statistics
import time

import psutil


def collect(roots):
    rows = {}
    for root in roots:
        try:
            if not root.is_running():
                continue
            processes = [root, *root.children(recursive=True)]
        except psutil.Error:
            continue
        for process in processes:
            try:
                key = (process.pid, process.create_time())
                if key in rows:
                    continue
                with process.oneshot():
                    times = process.cpu_times()
                    memory = process.memory_info()
                    private = memory.private if os.name == "nt" else None
                rows[key] = (times.user + times.system, memory.rss, private)
            except psutil.Error:
                continue
    return rows


def summary(samples):
    ordered = sorted(samples)
    if not ordered:
        return None
    return {
        "median": round(statistics.median(ordered), 2),
        "p95": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 2),
        "max": round(ordered[-1], 2),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, action="append", required=True, help="Jarvis root PID; repeat for detached helpers.")
    parser.add_argument("--mode", required=True, help="Label, e.g. tray-mic-off or tray-wake.")
    parser.add_argument("--seconds", type=float, default=600)
    parser.add_argument("--interval", type=float, default=1)
    args = parser.parse_args()
    if not (math.isfinite(args.seconds) and math.isfinite(args.interval) and 0 < args.interval <= args.seconds):
        parser.error("Use a positive sampling interval no longer than the observation.")
    try:
        roots = [psutil.Process(pid) for pid in dict.fromkeys(args.pid) if pid > 0]
    except psutil.Error as error:
        parser.error(str(error))
    if not roots:
        parser.error("Provide a running Jarvis PID.")
    started = previous_at = time.monotonic()
    previous = collect(roots)
    rss_samples, private_samples, cpu_samples, counts = [], [], [], []
    while time.monotonic() - started < args.seconds:
        remaining = args.seconds - (time.monotonic() - started)
        time.sleep(max(0, min(args.interval, remaining)))
        now = time.monotonic()
        current = collect(roots)
        if not current:
            raise SystemExit("No selected processes are available; check that Jarvis is still running.")
        vals = list(current.values())
        counts.append(len(vals))
        rss_samples.append(sum(row[1] for row in vals) / 2**20)
        if all(row[2] is not None for row in vals):
            private_samples.append(sum(row[2] for row in vals) / 2**20)
        common = current.keys() & previous.keys()
        if common and now > previous_at:
            used = sum(max(0, current[key][0] - previous[key][0]) for key in common)
            cpu_samples.append(100 * used / (now - previous_at))
        previous, previous_at = current, now
    print(json.dumps({
        "mode": args.mode, "root_pids": list(dict.fromkeys(args.pid)),
        "elapsed_seconds": round(time.monotonic() - started, 2), "samples": len(counts),
        "process_count": summary(counts), "working_set_sum_mib": summary(rss_samples),
        "private_commit_mib_windows": summary(private_samples),
        "cpu_percent_of_one_core": summary(cpu_samples),
    }, indent=2))


if __name__ == "__main__":
    main()

