# Everything the repository runs with open tools: C++ kernels, RTL simulation, proofs, figures. Not here: the open HLS tool
# (only needed to generate hw/gen again) and the vendor tools.
FROM mcr.microsoft.com/devcontainers/base:ubuntu-24.04
RUN apt-get update && apt-get install -y --no-install-recommends \
        g++ make iverilog verilator zlib1g-dev tcl librsvg2-bin fonts-inter python3 python3-venv \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/venv && chown -R vscode:vscode /opt/venv
ENV VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:$PATH
