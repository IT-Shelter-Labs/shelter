"""Compare the SciPy and Rust audio resamplers without loading model weights."""
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
CHILD = """
import json, statistics, time
started = time.perf_counter()
from shelter_core import main, native_runtime
import numpy as np
import psutil
expect_native = {expect_native}
if bool(native_runtime.LIBRARY) != expect_native:
    raise SystemExit(native_runtime.ERROR or 'Rust audio library is missing. Run tools/build_native.py first.')
if expect_native:
    resample = native_runtime.resample_poly
else:
    from scipy.signal import resample_poly as resample
x = np.random.default_rng(42).normal(0, .1, 8192).astype(np.float32)
samples = resample(x, 1, 2)
startup_ms = (time.perf_counter() - started) * 1000
assert samples.size == 4096 and np.isfinite(samples).all()
rss_mib = psutil.Process().memory_info().rss / 2**20
times = []
for _ in range(100):
    t = time.perf_counter()
    resample(x, 1, 2)
    times.append(time.perf_counter() - t)
print(json.dumps(dict(startup_ms=startup_ms, rss_mib=rss_mib, resample_us=statistics.median(times)*1e6)))
"""


def main():
    cases = {}
    for name, enabled in (("scipy", False), ("rust", True)):
        rows = []
        for _ in range(3):
            env = {**os.environ, "JARVIS_NATIVE": "1" if enabled else "0"}
            data = subprocess.check_output(
                [sys.executable, "-B", "-c", CHILD.format(expect_native=enabled)],
                cwd=ROOT, env=env, text=True, timeout=30,
            )
            rows.append(json.loads(data.strip().splitlines()[-1]))
        cases[name] = {key: statistics.median(row[key] for row in rows) for key in rows[0]}
    print(json.dumps({
        "scope": "Core imports and 8192 float32 samples, 32 kHz to 16 kHz; no ASR/LLM/TTS weights or desktop WebView",
        "cases": cases,
    }, indent=2))


if __name__ == "__main__":
    main()
