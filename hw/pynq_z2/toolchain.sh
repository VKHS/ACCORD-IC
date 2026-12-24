#!/usr/bin/env bash
# The tools that turn the overlay's netlist into a bitstream, at the versions the recorded build used, into one folder.
#
#   hw/pynq_z2/toolchain.sh [FOLDER]        default: build/toolchain; then  export OPENXC7=FOLDER
#
# It takes fasm2frames and xc7frames2bit from the openXC7 release, and builds nextpnr itself from source, because of three things:
#
#   * The release of 2026-12-17 writes no setting for a multiplier with one register at its input, and the overlay has such
#     multipliers. The commit below has the correction (openXC7/nextpnr#351).
#   * The static placer does not know that a Zynq has no slices where its processor is. It puts logic there and then has to
#     carry it across the chip, and the result cannot be routed.
#   * The router looks for the pins of the processor in the wrong place, so every net at the PS costs it a long search in vain,
#     in every pass.
#
# nextpnr-zynq.patch, beside this script, mends the last two. The third part, fasm2netlist, comes with nextpnr. It reads a
# bitstream back into a netlist and proves it equal to the synthesis (hw/pynq_z2/readback.py). readback.patch makes the proof quick
# enough for this design, seconds instead of hours, and mends the reading of memory rows with a single one in them.
#
# Needs git, curl, cmake, a C++17 compiler, Boost (program_options, iostreams), Eigen 3, Python 3 (PyPy is faster), 4 GB of
# memory and about ten minutes. On Ubuntu:
#   apt install git curl cmake g++ libboost-program-options-dev libboost-iostreams-dev libeigen3-dev pypy3
set -euo pipefail

RELEASE=2026-12-17
NEXTPNR=fbefa69ef5073a5d6bbb72d16bdd25b6a95a7a17
XRAY_DB=61b0b32f79d3b6d71f5731429916bd8908c55812

here=$(cd "$(dirname "$0")" && pwd)
to=${1:-$here/../../build/toolchain}
mkdir -p "$to"
to=$(cd "$to" && pwd)
work=$to/work
mkdir -p "$work"

if [ ! -x "$to/bin/fasm2frames" ]; then
    archive=openxc7-toolchain-linux-x86-64-${RELEASE//-/}.tgz
    from=https://github.com/openXC7/distribution/releases/download/$RELEASE
    (cd "$work" && curl -sSfLO "$from/$archive" && curl -sSfLO "$from/SHA256SUMS" && sha256sum -c --ignore-missing SHA256SUMS)
    tar xzf "$work/$archive" -C "$to"
    rm "$work/$archive"
fi

if [ ! -d "$to/prjxray-db/zynq7" ]; then
    git clone -q --filter=blob:none --no-checkout https://github.com/openXC7/prjxray-db.git "$to/prjxray-db"
    git -C "$to/prjxray-db" sparse-checkout set zynq7
    git -C "$to/prjxray-db" checkout -q "$XRAY_DB"
fi

if [ ! -d "$work/nextpnr" ]; then
    git clone -q --filter=blob:none --no-checkout https://github.com/openXC7/nextpnr.git "$work/nextpnr"
    git -C "$work/nextpnr" checkout -q "$NEXTPNR"
    git -C "$work/nextpnr" submodule update -q --init --depth 1 himbaechel/uarch/xilinx/meta 3rdparty/fasm2netlist
    git -C "$work/nextpnr/3rdparty/fasm2netlist" submodule update -q --init --depth 1 third_party/cadical
    git -C "$work/nextpnr" apply "$here/nextpnr-zynq.patch"
    git -C "$work/nextpnr/3rdparty/fasm2netlist" apply "$here/readback.patch"
fi
python=$(command -v pypy3 || command -v python3)
cmake -S "$work/nextpnr" -B "$work/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$to" -DBUILD_PYTHON=OFF \
    -DARCH=himbaechel -DHIMBAECHEL_UARCH=xilinx -DHIMBAECHEL_SPLIT=ON -DHIMBAECHEL_XILINX_DEVICES=xc7z020 \
    -DHIMBAECHEL_PRJXRAY_DB="$to/prjxray-db" -DXilinxChipdb_Python3_EXECUTABLE="$python"
cmake --build "$work/build" --parallel "$(nproc)"
cmake --install "$work/build"
cmake -S "$work/nextpnr/3rdparty/fasm2netlist" -B "$work/readback" -DCMAKE_BUILD_TYPE=Release
cmake --build "$work/readback" --parallel "$(nproc)"
cp "$work/readback/tileverilog" "$work/readback/lvs_equiv" "$to/bin/"
rm -rf "$work"
echo "done: export OPENXC7=$to"
