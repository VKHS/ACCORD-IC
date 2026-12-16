"""
gnnacc_health.py — board health snapshot for long runs on the Ultra96 (or any Linux host)
=========================================================================================

``board_health()`` returns, best effort and without raising, what Linux exposes about the
board's state: die/board temperatures (thermal zones, hwmon, IIO/SYSMON channels), the current
and maximum CPU frequency of every core (throttling shows up here), load average, available
memory and free swap. Log it once per epoch next to the accuracy: a change in the PS clock or a
rising temperature can then be lined up with a change in the results.

    from gnnacc_health import board_health
    print(board_health())

Values are read from sysfs/procfs; a quantity that the kernel does not expose is simply absent.
"""
from __future__ import annotations

import glob
import os
from typing import Dict, Optional


def _read(path: str) -> Optional[str]:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _num(path: str) -> Optional[float]:
    s = _read(path)
    try:
        return float(s) if s is not None else None
    except ValueError:
        return None


def temperatures(root: str = "/") -> Dict[str, float]:
    """Temperatures in degrees C, keyed by source and channel name."""
    out: Dict[str, float] = {}
    for z in sorted(glob.glob(os.path.join(root, "sys/class/thermal/thermal_zone*"))):
        t = _num(os.path.join(z, "temp"))
        if t is not None:
            out[f"thermal:{_read(os.path.join(z, 'type')) or os.path.basename(z)}"] = t / 1000.0
    for h in sorted(glob.glob(os.path.join(root, "sys/class/hwmon/hwmon*"))):
        name = _read(os.path.join(h, "name")) or os.path.basename(h)
        for f in sorted(glob.glob(os.path.join(h, "temp*_input"))):
            t = _num(f)
            if t is not None:
                label = _read(f.replace("_input", "_label")) or os.path.basename(f)[: -len("_input")]
                out[f"hwmon:{name}:{label}"] = t / 1000.0
    for d in sorted(glob.glob(os.path.join(root, "sys/bus/iio/devices/iio:device*"))):
        name = _read(os.path.join(d, "name")) or os.path.basename(d)
        for raw in sorted(glob.glob(os.path.join(d, "in_temp*_raw"))):
            base = raw[: -len("_raw")]
            r, scale, offset = _num(raw), _num(base + "_scale"), _num(base + "_offset") or 0.0
            if r is not None and scale is not None:
                label = _read(base + "_label") or os.path.basename(base)
                out[f"iio:{name}:{label}"] = (r + offset) * scale / 1000.0
        for f in sorted(glob.glob(os.path.join(d, "in_temp*_input"))):
            t = _num(f)
            if t is not None:
                out[f"iio:{name}:{os.path.basename(f)[: -len('_input')]}"] = t / 1000.0
    return out


def cpu_frequencies_mhz(root: str = "/") -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for c in sorted(glob.glob(os.path.join(root, "sys/devices/system/cpu/cpu[0-9]*"))):
        cur = _num(os.path.join(c, "cpufreq/scaling_cur_freq"))
        mx = _num(os.path.join(c, "cpufreq/cpuinfo_max_freq"))
        if cur is not None:
            out[os.path.basename(c)] = {"cur": cur / 1000.0, "max": (mx or 0.0) / 1000.0}
    return out


def memory_mb(root: str = "/") -> Dict[str, float]:
    out: Dict[str, float] = {}
    s = _read(os.path.join(root, "proc/meminfo")) or ""
    for line in s.splitlines():
        k, _, v = line.partition(":")
        if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree", "CmaTotal", "CmaFree"):
            try:
                out[k] = float(v.split()[0]) / 1024.0
            except (ValueError, IndexError):
                pass
    return out


def board_health(root: str = "/") -> Dict[str, object]:
    """One snapshot; never raises. Keys: temps_c, cpu_mhz, cpu_throttled, loadavg, mem_mb."""
    h: Dict[str, object] = {}
    try:
        h["temps_c"] = temperatures(root)
        freqs = cpu_frequencies_mhz(root)
        h["cpu_mhz"] = freqs
        h["cpu_throttled"] = any(v["max"] and v["cur"] < v["max"] for v in freqs.values())
        h["mem_mb"] = memory_mb(root)
        la = _read(os.path.join(root, "proc/loadavg"))
        h["loadavg"] = [float(x) for x in la.split()[:3]] if la else None
    except Exception as e:  # pragma: no cover - never let monitoring break a run
        h["error"] = repr(e)
    return h


def flat(h: Dict[str, object]) -> Dict[str, float]:
    """Flatten a snapshot into scalar columns for a CSV log (max temperature, min CPU MHz, ...)."""
    row: Dict[str, float] = {}
    temps = h.get("temps_c") or {}
    if temps:
        row["temp_max_c"] = max(temps.values())
    freqs = h.get("cpu_mhz") or {}
    if freqs:
        row["cpu_mhz_min"] = min(v["cur"] for v in freqs.values())
        row["cpu_mhz_max_allowed"] = max(v["max"] for v in freqs.values())
    mem = h.get("mem_mb") or {}
    for k in ("MemAvailable", "SwapFree", "CmaFree"):
        if k in mem:
            row[f"mem_{k}_mb"] = mem[k]
    la = h.get("loadavg")
    if la:
        row["load1"] = la[0]
    return row
