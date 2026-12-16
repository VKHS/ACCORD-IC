"""
gnnacc_emulated.py — a software stand-in for a PYNQ overlay that holds the gnnacc IP
===================================================================================

``EmulatedOverlay`` and ``allocate`` mimic the parts of ``pynq.Overlay`` / ``pynq.allocate`` that
the GNNACC driver and the CIFAR-100 notebook use, with the bit-exact model of gnnacc_ref.py in
place of the hardware. Use it to run the PS-side code (driver, sanity check, the notebook's PL
evaluation path) on a PC without the board:

    from gnnacc_emulated import EmulatedOverlay, allocate
    ol = EmulatedOverlay(qbits=8)
    acc = GNNACCDriver(ol, "gnnacc_0", allocator=allocate)

What is emulated
  * buffers: NumPy arrays with a ``physical_address`` in one emulated address space, and no-op
    ``flush`` / ``invalidate`` (``freebuffer`` / ``close`` release the address);
  * the IP: an AXI-Lite register file with ap_ctrl_hs semantics at offset 0 (ap_start starts the
    call, ap_done is cleared on read, ap_idle), the argument registers under one of the naming
    styles the HLS flow produces, and ``register_map`` attribute access; writing ap_start runs
    one model call on the buffers the pointer registers point at.
What is not: timing, cache coherency effects, AXI errors. Wrong addresses raise immediately.
"""
from __future__ import annotations

import itertools
from typing import Callable, Any, Dict, Optional, Tuple

import numpy as np

from gnnacc_ref import Build, GNNACCModel

_BASE = 0x7000_0000
_next = itertools.count()
_SPACE: Dict[int, "EmulatedBuffer"] = {}


class EmulatedBuffer(np.ndarray):
    """np.ndarray with the PYNQ buffer attributes the driver uses."""

    def __new__(cls, shape, dtype=np.uint32):
        obj = np.zeros(shape, dtype=dtype).view(cls)
        size = max(1, obj.nbytes)
        addr = _BASE + next(_next) * 0x0100_0000      # 16 MiB apart: no overlap for realistic sizes
        if size > 0x0100_0000:
            raise ValueError("emulated buffers are limited to 16 MiB")
        obj.physical_address = addr
        obj.device_address = addr
        _SPACE[addr] = obj
        return obj

    def __array_finalize__(self, obj):
        if obj is None:
            return
        self.physical_address = getattr(obj, "physical_address", 0)
        self.device_address = getattr(obj, "device_address", 0)

    def flush(self):
        pass

    def invalidate(self):
        pass

    def sync_to_device(self):
        pass

    def sync_from_device(self):
        pass

    def freebuffer(self):
        _SPACE.pop(getattr(self, "physical_address", None), None)

    def close(self):
        self.freebuffer()


def allocate(shape, dtype=np.uint32, **_):
    return EmulatedBuffer(shape, dtype=dtype)


def resolve(addr: int, dtype, nbytes_hint: int = 0) -> Optional[np.ndarray]:
    """Flat view, with element type ``dtype``, of the emulated memory starting at ``addr``."""
    if addr == 0:
        return None
    for base, buf in _SPACE.items():
        raw = np.asarray(buf).view(np.uint8).reshape(-1)
        if base <= addr < base + max(1, raw.size):
            off = addr - base
            item = np.dtype(dtype).itemsize
            if off % item:
                raise ValueError(f"address 0x{addr:x} is not aligned to {item} bytes")
            return raw[off:off + ((raw.size - off) // item) * item].view(dtype)
    raise ValueError(f"address 0x{addr:x} does not point into an emulated buffer")


SCALARS = ("x_format", "load_w", "load_adj", "clear_state", "debug_level", "profile_enable", "abort_flag",
           "num_nodes", "num_edges", "x_nnz", "f_in", "f_out", "x_stride", "w_stride", "out_stride")
POINTERS = (("row_ptr", np.int32), ("col_idx", np.int32), ("adj_val", np.int8), ("x_dense", np.int8),
            ("x_row_ptr", np.int32), ("x_col_idx", np.int32), ("x_val", np.int8), ("W", np.int8),
            ("out", np.int32), ("status_out", np.int32))


class _Register:
    def __init__(self, ip: "EmulatedIP", name: str, address: int, width: int):
        self._ip, self.name, self.address, self.width = ip, name, address, width

    def __int__(self):
        return self._ip._get(self.name)

    def __index__(self):
        return self._ip._get(self.name)

    def __repr__(self):
        return f"Register({self.name}=0x{self._ip._get(self.name):x})"


class _CtrlRegister(_Register):
    @property
    def AP_START(self):
        return self._ip._ctrl & 1

    @AP_START.setter
    def AP_START(self, v):
        if v:
            self._ip.write(0x00, 1)

    @property
    def AP_DONE(self):
        return (self._ip.read(0x00) >> 1) & 1

    @property
    def AP_IDLE(self):
        return (self._ip._ctrl >> 2) & 1


class _RegisterMap:
    def __init__(self, ip: "EmulatedIP"):
        object.__setattr__(self, "_ip", ip)

    def __getattr__(self, name):
        ip = object.__getattribute__(self, "_ip")
        if name == "CTRL":
            return _CtrlRegister(ip, "CTRL", 0x00, 32)
        if name in ip._layout:
            addr, width = ip._layout[name]
            return _Register(ip, name, addr, width)
        raise AttributeError(name)

    def __setattr__(self, name, value):
        ip = object.__getattribute__(self, "_ip")
        if name not in ip._layout:
            raise AttributeError(f"register map has no '{name}'")
        ip._set(name, int(value))

    def __dir__(self):
        return ["CTRL", *object.__getattribute__(self, "_ip")._layout]

    def __repr__(self):
        ip = object.__getattribute__(self, "_ip")
        return "RegisterMap {\n" + "\n".join(f"  {n} = {ip._get(n)}" for n in ip._layout) + "\n}"


class _MMIO:
    def __init__(self, base_addr):
        self.base_addr = base_addr


class EmulatedIP:
    """AXI-Lite view of one gnnacc instance. ``naming`` selects the pointer-register style:
    "split12" (<p>_1 / <p>_2, out renamed out_r), "split01" (<p>_0 / <p>_1) or "single64" (<p>)."""

    def __init__(self, build: Build, naming: str = "split12", base_addr: int = 0xA000_0000):
        self.model = GNNACCModel(build)
        self.naming = naming
        self.mmio = _MMIO(base_addr)
        self._ctrl = 0x4               # idle
        self._vals: Dict[str, int] = {}
        self._layout: Dict[str, Tuple[int, int]] = {}
        self._ptr_regs: Dict[str, Tuple[str, ...]] = {}
        off = 0x10
        for s in SCALARS:
            self._layout[s] = (off, 32)
            off += 8
        for p, _ in POINTERS:
            base = "out_r" if (p == "out" and naming == "split12") else p
            if naming == "single64":
                names = (base,)
                self._layout[base] = (off, 64)
            else:
                lo, hi = (f"{base}_1", f"{base}_2") if naming == "split12" else (f"{base}_0", f"{base}_1")
                names = (lo, hi)
                self._layout[lo] = (off, 32)
                self._layout[hi] = (off + 4, 32)
            self._ptr_regs[p] = names
            off += 12
        self._by_addr = {a: n for n, (a, w) in self._layout.items()}
        self.register_map = _RegisterMap(self)
        self.calls = 0
        # Test hook: fault(out, status) is called after each run and may alter the output buffer,
        # e.g. to check that host code detects a PL fault that leaves the status code at 0.
        self.fault: Optional[Callable[[np.ndarray, Optional[np.ndarray]], None]] = None

    # registers
    def _get(self, name):
        return self._vals.get(name, 0)

    def _set(self, name, value):
        width = self._layout[name][1]
        self._vals[name] = int(value) & ((1 << width) - 1)

    def read(self, offset: int) -> int:
        if offset == 0x00:
            v = self._ctrl
            self._ctrl &= ~0x2         # ap_done is clear-on-read
            return v
        name = self._by_addr.get(offset)
        return self._get(name) & 0xFFFFFFFF if name else 0

    def write(self, offset: int, value: int) -> None:
        if offset == 0x00:
            if int(value) & 1:
                self._run()
            return
        name = self._by_addr.get(offset)
        if name is None:
            raise ValueError(f"no register at offset 0x{offset:x}")
        self._set(name, value)

    def _ptr(self, p: str) -> int:
        regs = self._ptr_regs[p]
        if len(regs) == 1:
            return self._get(regs[0])
        return self._get(regs[0]) | (self._get(regs[1]) << 32)

    @staticmethod
    def _signed(v: int) -> int:
        v &= 0xFFFFFFFF
        return v - (1 << 32) if v & 0x80000000 else v

    def _run(self):
        self._ctrl &= ~0x4
        args = {s: self._signed(self._get(s)) for s in SCALARS}
        arrays = {p: resolve(self._ptr(p), dt) for p, dt in POINTERS}
        status = arrays.pop("status_out")
        out = arrays.pop("out")
        words = self.model.call(**args, **arrays, out=out, status=status is not None)
        if status is not None and words is not None:
            status[: words.size] = words.astype(np.int64).astype(np.int32)
        if self.fault is not None and out is not None:
            self.fault(out, status)
        self.calls += 1
        self._ctrl |= 0x2 | 0x4         # done + idle


class EmulatedOverlay:
    """Minimal ``pynq.Overlay`` look-alike exposing ``gnnacc_0`` (and 'ps' in ip_dict)."""

    def __init__(self, bitfile: Optional[str] = None, *, qbits: Optional[int] = None, build: Optional[Build] = None,
                 naming: str = "split12", ip_name: str = "gnnacc_0", legacy: bool = False, download: bool = True, **_):
        if build is None:
            from gnnacc_pynq_driver import qbits_from_bitfile
            q = qbits or (qbits_from_bitfile(bitfile) if bitfile else None) or 8
            build = Build(qbits=q, legacy=legacy, revision=0 if legacy else Build().revision)
        self.bitfile_name = bitfile or f"emulated_gnnacc_q{build.qbits}.bit"
        ip = EmulatedIP(build, naming=naming)
        setattr(self, ip_name, ip)
        self.ip_dict: Dict[str, Any] = {
            ip_name: {"phys_addr": ip.mmio.base_addr, "addr_range": 0x10000, "type": "xilinx.com:hls:gnnacc:1.0"},
            "ps": {"type": "xilinx.com:ip:zynq_ultra_ps_e:3.5"},
        }

    def free(self):
        pass
