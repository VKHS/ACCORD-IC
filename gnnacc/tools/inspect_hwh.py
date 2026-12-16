#!/usr/bin/env python3
"""Check that a .hwh describes a processing system and an address-mapped GNNACC instance.

  python3 inspect_hwh.py path/to/gnnacc_q8.hwh [--ip gnnacc] [--json]

PYNQ needs the top-level block-design handoff: a sub-design handoff (e.g. a SmartConnect's)
has no processing system and makes Overlay() fail with "list index out of range"; a handoff
in which the IP's AXI-Lite interface has no address range makes ol.ip_dict show only 'ps'.
Exit status: 0 when both a PS and an address-mapped instance are present, 1 otherwise, 2 on a
file or XML error.
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def inspect(path: Path, ip_substring: str = "gnnacc") -> dict:
    root = ET.fromstring(path.read_text(errors="ignore"))
    mods = root.findall(".//MODULE")
    ps = [m.attrib.get("INSTANCE", "") for m in mods
          if any(k in m.attrib.get("VLNV", "").lower() for k in ("zynq_ultra_ps_e", "processing_system7"))]
    ips = [m for m in mods if ip_substring in m.attrib.get("INSTANCE", "").lower()]
    names = [m.attrib.get("INSTANCE", "") for m in ips]
    ranges = [dict(mr.attrib) for mr in root.findall(".//MEMRANGE") if mr.attrib.get("INSTANCE", "") in names]
    return {
        "hwh": str(path), "modules": len(mods), "processing_systems": ps,
        "instances": [{"instance": m.attrib.get("INSTANCE"), "vlnv": m.attrib.get("VLNV")} for m in ips],
        "memranges": [{k: r.get(k) for k in ("INSTANCE", "BASEVALUE", "HIGHVALUE", "MASTERBUSINTERFACE",
                                               "SLAVEBUSINTERFACE") if k in r} for r in ranges],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("hwh", type=Path)
    ap.add_argument("--ip", default="gnnacc", help="substring of the IP instance name")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.hwh.is_file():
        print(f"ERROR: not found: {args.hwh}", file=sys.stderr)
        return 2
    try:
        info = inspect(args.hwh, args.ip.lower())
    except ET.ParseError as e:
        print(f"ERROR: failed to parse XML: {e}", file=sys.stderr)
        return 2
    ok = bool(info["processing_systems"]) and bool(info["memranges"])
    if args.json:
        print(json.dumps(dict(info, ok=ok), indent=1))
    else:
        print(f"HWH: {info['hwh']}  ({info['modules']} modules)")
        print("Processing systems:", info["processing_systems"] or "NONE (not a top-level handoff?)")
        print("Instances matching", repr(args.ip) + ":", [i["instance"] for i in info["instances"]] or "NONE")
        for r in info["memranges"]:
            print("  address range:", r)
        if info["instances"] and not info["memranges"]:
            print("No MEMRANGE for the IP: its AXI-Lite interface is not address-mapped (PYNQ will show only 'ps').")
        print("OK" if ok else "NOT USABLE BY PYNQ")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
