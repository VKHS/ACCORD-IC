"""AXI4-Lite register maps from the driver headers Vitis HLS generates (``x<ip>_hw.h``).

The headers define, per IP, ``X<IP>_<BUS>_ADDR_<ARG>_DATA`` for every scalar or pointer argument (with
``_BITS_<ARG>_DATA`` giving its width), ``..._ADDR_<ARG>_BASE`` / ``_HIGH`` with ``_WIDTH_`` and ``_DEPTH_``
for array arguments, and ``ADDR_AP_CTRL`` / ``GIE`` / ``IER`` / ``ISR`` for control. ``parse_hw_header``
turns that into a plain dict (JSON-serialisable), ``RegMap`` drives an MMIO object (anything with
``read(offset)`` and ``write(offset, value)``, such as ``pynq.MMIO``) through it.

    python -m accord.regmap xaccord_checker_top_hw.h > regmaps/checker.json

The IPs of the open HLS flow have a fixed layout (hw/rtl/accord_ip_regs.v), the one ``accord.virtual.REGMAP`` holds:

    python -m accord.regmap --open-hls checker > regmaps/checker.json

hw/pl/build_overlay.sh does this for either flow.
"""
from __future__ import annotations

import json
import re
import sys
import time

_ADDR = re.compile(r"^\s*#define\s+(\w+?)_ADDR_(\w+)\s+(0x[0-9a-fA-F]+|\d+)\b", re.M)
_BITS = re.compile(r"^\s*#define\s+\w+?_BITS_(\w+?)_DATA\s+(\d+)\b", re.M)
_WIDTH = re.compile(r"^\s*#define\s+\w+?_WIDTH_(\w+)\s+(\d+)\b", re.M)
_DEPTH = re.compile(r"^\s*#define\s+\w+?_DEPTH_(\w+)\s+(\d+)\b", re.M)
_CONTROL = ("AP_CTRL", "GIE", "IER", "ISR")

AP_START, AP_DONE, AP_IDLE, AP_READY = 0x1, 0x2, 0x4, 0x8
AP_AUTORESTART = 0x80


def parse_hw_header(text: str) -> dict:
    ctrl, regs, arrays = {}, {}, {}
    for _, reg, val in _ADDR.findall(text):
        v = int(val, 0)
        if reg in _CONTROL:
            ctrl[reg.lower()] = v
        elif reg.endswith("_DATA"):
            regs[reg[:-5]] = {"addr": v, "bits": 32}
        elif reg.endswith("_BASE"):
            arrays.setdefault(reg[:-5], {})["base"] = v
        elif reg.endswith("_HIGH"):
            arrays.setdefault(reg[:-5], {})["high"] = v
    for name, bits in _BITS.findall(text):
        if name in regs:
            regs[name]["bits"] = int(bits)
    for name, w in _WIDTH.findall(text):
        if name in arrays:
            arrays[name]["width"] = int(w)
    for name, d in _DEPTH.findall(text):
        if name in arrays:
            arrays[name]["depth"] = int(d)
    if "ap_ctrl" not in ctrl:
        raise ValueError("no ADDR_AP_CTRL found: not a Vitis HLS driver header")
    return dict(control=ctrl, scalars=regs, arrays=arrays)


class RegMap:
    def __init__(self, mmio, regmap: dict):
        self.mmio, self.m = mmio, regmap

    def _scalar(self, name: str) -> dict:
        try:
            return self.m["scalars"][name.upper()]
        except KeyError:
            raise KeyError(f"no scalar register {name!r}; have {sorted(self.m['scalars'])}") from None

    def write(self, name: str, value: int) -> None:
        r = self._scalar(name)
        v = int(value) & ((1 << r["bits"]) - 1)
        self.mmio.write(r["addr"], v & 0xFFFFFFFF)
        if r["bits"] > 32:
            self.mmio.write(r["addr"] + 4, (v >> 32) & 0xFFFFFFFF)

    def read(self, name: str) -> int:
        r = self._scalar(name)
        v = self.mmio.read(r["addr"])
        if r["bits"] > 32:
            v |= self.mmio.read(r["addr"] + 4) << 32
        return v

    def write_array(self, name: str, values) -> None:
        try:
            a = self.m["arrays"][name.upper()]
        except KeyError:
            raise KeyError(f"no array register {name!r}; have {sorted(self.m['arrays'])}") from None
        w = a["width"]
        if len(values) > a["depth"]:
            raise ValueError(f"{name}: {len(values)} elements exceed depth {a['depth']}")
        for n, x in enumerate(values):
            v = int(x) & ((1 << w) - 1)
            base = a["base"] + n * (w // 8)
            self.mmio.write(base, v & 0xFFFFFFFF)
            if w > 32:
                self.mmio.write(base + 4, (v >> 32) & 0xFFFFFFFF)

    def read_array(self, name: str, count: int | None = None) -> list[int]:
        """The first ``count`` elements (all by default) of an array argument, such as the counters of an IP."""
        try:
            a = self.m["arrays"][name.upper()]
        except KeyError:
            raise KeyError(f"no array register {name!r}; have {sorted(self.m['arrays'])}") from None
        n = a["depth"] if count is None else count
        if n > a["depth"]:
            raise ValueError(f"{name}: {n} elements exceed depth {a['depth']}")
        return [self.mmio.read(a["base"] + i * (a["width"] // 8)) for i in range(n)]

    def start(self) -> None:
        self.mmio.write(self.m["control"]["ap_ctrl"], AP_START)

    def autostart(self) -> None:
        """Start the IP and let it restart itself after every call (ap_start with auto_restart), which is how
        an IP that runs from stream to stream is left running."""
        self.mmio.write(self.m["control"]["ap_ctrl"], AP_START | AP_AUTORESTART)

    def wait_done(self, timeout_s: float = 1.0) -> None:
        """Poll ap_ctrl until ap_done is set (it clears on read, as in the generated drivers)."""
        t0 = time.monotonic()
        while not self.mmio.read(self.m["control"]["ap_ctrl"]) & AP_DONE:
            if time.monotonic() - t0 > timeout_s:
                raise TimeoutError("IP did not signal ap_done")

    def call(self, args: dict, arrays: dict | None = None, timeout_s: float = 1.0) -> None:
        """Write the scalar and pointer arguments, start the IP and wait for it to finish."""
        for k, v in args.items():
            self.write(k, v)
        for k, v in (arrays or {}).items():
            self.write_array(k, v)
        self.start()
        self.wait_done(timeout_s)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "--open-hls" and argv[1] in ("producer", "checker"):
        from .virtual import REGMAP
        m = REGMAP[argv[1]]
    elif len(argv) == 1 and not argv[0].startswith("-"):
        with open(argv[0], encoding="utf-8") as f:
            m = parse_hw_header(f.read())
    else:
        print(__doc__, file=sys.stderr)
        return 2
    print(json.dumps(m, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
