"""The state machine of a generated IP, written as one register bit per state.

Bambu writes the controller of an IP as one ``case`` over all states: some 600 states here, each of which lists the
multiplexer selects and register enables it sets, about 1,700 of them. A synthesis tool has to turn that inside out
before it can map it: what the datapath waits for is the other view, *in which states is this enable high*. Left to the
tools, the state number is decoded for every enable, which puts four to five levels of LUTs in front of every
multiplexer of the datapath, and makes the mapping slow.

``rewrite`` turns it inside out once, in the Verilog. The tool is asked for a one-hot code (``--fsm-encoding=one-hot``),
so state k is bit k of the register, and every output becomes a sum of products of these bits and of the conditions
under which a state sets it:

    wire way_10_0 = state[10] & OUT_MULTIIF_n51[0];          a way out of state 10
    assign wrenable_reg_59 = state[7] | way_10_0 | ...;      the enable of a register
    assign next[15] = way_10_0 | state[164] | ...;           the next state

States, conditions, outputs and the cycle in which each happens stay as they are: it is the same machine. ``compare``
checks that with Verilator, from the two texts: for every state, and for thousands of settings of the datapath's
signals, all outputs and the next state are equal. hls/bambu/build.py does both for each IP it generates.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

NOTE = ("// Written by hls/bambu/controller.py from the case statement of the tool: one register bit per state; an output is the sum of the\n"
        "// states, and of the ways out of them, in which the tool sets it.\n")
STATE = re.compile(r"\n  reg \[(\d+):0\] present_state=S_(\d+), next_state;")
CLOCKED = re.compile(r"\n  always @\(posedge clock\)\s+if\(reset == 1'b0\) present_state <= S_(\d+);\s+else present_state <= next_state;")
CODES = re.compile(r"\bS_(\d+) = (\d+)'b([01]+)")


def find(verilog: str) -> tuple[int, int]:
    """Where the module with the state machine begins and ends."""
    i = verilog.index("case (present_state)")
    return verilog.rindex("\nmodule ", 0, i) + 1, verilog.index("endmodule", i) + len("endmodule")


# ------------------------------------------------------------------------------------------- reading
class Reader:
    """The statements the tool writes: assignments of a constant or a signal, if/else on one bit, casez on a vector."""

    def __init__(self, text: str):
        self.t, self.i = re.findall(r"\d+'b[01?]+|\w+|==|[()=:;]", text), 0
        if (rest := re.sub(r"\d+'b[01?]+|\w+|==|[()=:;]|\s", "", text)):
            raise ValueError(f"the controller has something this reader does not know: {rest[:40]!r}")

    def peek(self) -> str:
        return self.t[self.i] if self.i < len(self.t) else ""

    def take(self, want: str | None = None) -> str:
        x = self.peek()
        if want is not None and x != want:
            raise ValueError(f"{want!r} expected and {x!r} found after {' '.join(self.t[max(0, self.i - 6):self.i])}")
        self.i += 1
        return x

    def statement(self):
        x = self.peek()
        if x == "begin":
            self.take()
            out = []
            while self.peek() != "end":
                out.append(self.statement())
            self.take()
            return ("sequence", out)
        if x == "if":
            self.take()
            self.take("(")
            signal = self.take()
            self.take("==")
            value = self.take()
            self.take(")")
            yes, no = self.statement(), ("sequence", [])
            if self.peek() == "else":
                self.take()
                no = self.statement()
            return ("branch", signal, [(value, yes)], no)
        if x == "casez":
            self.take()
            self.take("(")
            signal = self.take()
            self.take(")")
            arms, rest = [], ("sequence", [])
            while self.peek() != "endcase":
                pattern = self.take()
                self.take(":")
                body = self.statement()
                if pattern == "default":
                    rest = body
                else:
                    arms.append((pattern, body))
            self.take()
            return ("branch", signal, arms, rest)
        name = self.take()
        self.take("=")
        value = self.take()
        self.take(";")
        return ("assign", name, value)


def ways(statement, values: dict, taken: tuple, then) -> None:
    """Every way through a statement: calls then(values, taken), the values at the end and the branches taken, each as
    (signal, pattern, patterns that were tried before it); the pattern of a default is None."""
    kind = statement[0]
    if kind == "assign":
        then({**values, statement[1]: statement[2]}, taken)
    elif kind == "sequence":
        def step(k):
            return lambda v, t: then(v, t) if k == len(statement[1]) else ways(statement[1][k], v, t, step(k + 1))
        step(0)(values, taken)
    else:
        _, signal, arms, rest = statement
        for k, (pattern, body) in enumerate(arms):
            ways(body, values, (*taken, (signal, pattern, tuple(p for p, _ in arms[:k]))), then)
        ways(rest, values, (*taken, (signal, None, tuple(p for p, _ in arms))), then)


# ------------------------------------------------------------------------------------------- writing
def literals(signal: str, pattern: str, width: dict) -> list[str]:
    """A pattern as a product of the bits it names."""
    out = []
    for k, b in enumerate(reversed(pattern.split("'b")[1])):
        if b != "?":
            out.append(("" if b == "1" else "~") + (signal if width[signal] == 1 else f"{signal}[{k}]"))
    return out


def product(taken: tuple, width: dict) -> list[str]:
    out = []
    for signal, pattern, before in taken:
        for p in before:                                       # casez takes the first arm that fits
            lit = literals(signal, p, width)
            out.append(lit[0][1:] if lit[0][0] == "~" else "~" + lit[0]) if len(lit) == 1 else out.append(f"~({' & '.join(lit)})")
        if pattern is not None:
            out += literals(signal, pattern, width)
    return list(dict.fromkeys(out))


def total(name: str, terms: list[str]) -> str:
    """assign name = the sum of the terms, in lines that can be read."""
    lines, line = [], f"  assign {name} ="
    for k, t in enumerate(terms or ["1'b0"]):
        s = f" | {t}" if k else f" {t}"
        if len(line) + len(s) > 140:
            lines.append(line)
            line = "   "
        line += s
    return "\n".join([*lines, line + ";"])


def rewrite(verilog: str) -> tuple[str, dict]:
    """The file of an IP with its state machine as sums of products, and what it consists of."""
    begin, end = find(verilog)
    module = verilog[begin:end]
    state, clocked = STATE.search(module), CLOCKED.search(module)
    if not state or not clocked or state.group(2) != clocked.group(1):
        raise ValueError("the state register of the controller does not look as expected")
    n, first = int(state.group(1)) + 1, int(state.group(2))
    codes = {int(k): b for k, w, b in CODES.findall(module) if int(w) == n}
    if sorted(codes) != list(range(n)) or any(b[::-1].find("1") != k or b.count("1") != 1 for k, b in codes.items()):
        raise ValueError("the code of the states is not one bit per state: --fsm-encoding=one-hot")
    width = {name: int(w or 0) + 1 for w, name in re.findall(r"\n  input (?:\[(\d+):0\] )?(\w+);", module)}
    outputs = re.findall(r"\n  output (\w+);", module)

    block = module[module.rindex("always @(*)", 0, module.index("case (present_state)")):]
    at = block.index("case (present_state)")
    defaults = dict(re.findall(r"(\w+) = (1'b[01]);", block[:at]))
    if set(outputs) != set(defaults):
        raise ValueError("an output of the controller has no default")
    body = block[at + len("case (present_state)"):block.rindex("endcase")]
    read, states = Reader(body), {}
    while read.peek():
        label = read.take()
        read.take(":")
        states[label] = read.statement()
    if set(states) != {f"S_{k}" for k in range(n)} | {"default"}:
        raise ValueError("the case of the controller does not list every state once")

    wires, sums, following = [], {o: [] for o in outputs}, {k: [] for k in range(n)}
    for k in range(n):
        out: list = []
        ways(states[f"S_{k}"], defaults, (), lambda v, t: out.append((v, product(t, width))))
        names = [f"way_{k}_{q}" if p else f"state[{k}]" for q, (_, p) in enumerate(out)]
        wires += [f"  wire {name} = {' & '.join([f'state[{k}]', *p])};" for name, (_, p) in zip(names, out) if p]

        def collect(into: list, values: list) -> None:
            if all(v == "1'b1" for v in values):
                into.append(f"state[{k}]")
            else:
                into += [name if v == "1'b1" else f"{name} & {v}" for name, v in zip(names, values) if v != "1'b0"]
        for o in outputs:
            collect(sums[o], [v[o] for v, _ in out])
        goals = [int(v["next_state"][2:]) for v, _ in out]
        for g in sorted(set(goals)):
            collect(following[g], ["1'b1" if x == g else "1'b0" for x in goals])

    head = module[:clocked.start()]
    head = re.sub(r"\n  parameter \[.*?;", "", head, flags=re.S)
    head = re.sub(r"\n  reg [^\n]*", "", head).rstrip()
    start = f"{n}'d1 << {first}"
    text = [head, "", NOTE.replace("//", "  //").rstrip(), f'  (* fsm_encoding = "none" *) reg [{n - 1}:0] state = {start};', f"  wire [{n - 1}:0] next;", "",
            "  always @(posedge clock)", f"    if (reset == 1'b0) state <= {start};", "    else state <= next;", "",
            *wires, "", *(total(f"next[{k}]", following[k]) for k in range(n)), "", *(total(o, sums[o]) for o in outputs), "endmodule"]
    return verilog[:begin] + "\n".join(text) + verilog[end:], {"states": n, "ways": len(wires), "outputs": len(outputs)}


# ------------------------------------------------------------------------------------------- checking
def opened(verilog: str, name: str) -> tuple[str, int, int]:
    """The controller of a file with its state register taken out: the state comes in and the next state goes out. In the tool's
    text the states get their numbers as codes, which leaves the statements as they are and makes them quick to simulate."""
    tools = "case (present_state)" in verilog
    at = verilog.index("case (present_state)" if tools else "  wire way_")
    module = verilog[verilog.rindex("\nmodule ", 0, at) + 1:verilog.index("endmodule", at) + len("endmodule")]
    if tools:
        n, old, new = int(STATE.search(module).group(1)) + 1, "present_state", "next_state"
        width = n.bit_length()
        module = CLOCKED.sub("", STATE.sub(f"\n  reg [{width - 1}:0] next_state;", module, count=1), count=1)
        module = re.sub(r"\n  parameter \[.*?;", f"\n  localparam [{width - 1}:0] " + ", ".join(f"S_{k} = {k}" for k in range(n)) + ";", module, count=1, flags=re.S)
    else:
        n, old, new = int(re.search(r"reg \[(\d+):0\] state = ", module).group(1)) + 1, "state", "next"
        width = n
        module = re.sub(r"\n  \(\* fsm_encoding[^\n]*", "", module, count=1)
        module = re.sub(r"\n  always @\(posedge clock\)\n[^\n]*\n[^\n]*", "", module, count=1)
    module = re.sub(r"^module \w+\(", f"module {name}({old}, {new}, ", module, count=1)
    return module.replace(");", f");\n  input [{width - 1}:0] {old};\n  output [{width - 1}:0] {new};", 1), n, width


def compare(tools: str, ours: str, work: Path, settings: int = 1000, timeout: int = 1800) -> int:
    """Whether two files of an IP have the same state machine: every state with this many random settings of the signals the
    controller looks at. A state looks at a few of them (the widest branch has five bits), so all its settings are among them.
    Returns the number of comparisons; raises AssertionError at the first difference."""
    work.mkdir(parents=True, exist_ok=True)
    (a, n, width), (b, m, _) = opened(tools, "of_the_tool"), opened(ours, "rewritten")
    assert n == m, f"{n} states and {m}"
    ins = [(int(w or 0) + 1, x) for w, x in re.findall(r"\n  input (?:\[(\d+):0\] )?(\w+);", a) if x not in ("clock", "reset", "present_state")]
    outs = re.findall(r"\n  output (\w+);", a)
    bits = sum(w for w, _ in ins)
    port, k = ", .clock(1'b0), .reset(1'b1)", 0
    for w, x in ins:
        port += f", .{x}(in[{k + w - 1}:{k}])"
        k += w
    each = range(len(outs))
    top = [f"module both(input [{width - 1}:0] state, input [{n - 1}:0] bit_of_state, input [{bits - 1}:0] in, output same);",
           f"  wire [{width - 1}:0] na;", f"  wire [{n - 1}:0] nb;", "  wire " + ", ".join(f"a{q}, b{q}" for q in each) + ";",
           "  of_the_tool one(.present_state(state), .next_state(na)" + port + "".join(f", .{o}(a{q})" for q, o in enumerate(outs)) + ");",
           "  rewritten two(.state(bit_of_state), .next(nb)" + port + "".join(f", .{o}(b{q})" for q, o in enumerate(outs)) + ");",
           f"  assign same = nb == {n}'d1 << na" + "".join(f" && a{q} == b{q}" for q in each) + ";", "endmodule"]
    (work / "both.v").write_text("\n".join([a, b, *top]) + "\n", encoding="utf-8")
    (work / "main.cpp").write_text(f"""// every state of the controller, with random settings of its inputs
#include "Vboth.h"
#include <cstdio>
#include <random>
int main() {{
  Vboth top; std::mt19937 rng(1); long n = 0;
  auto *bit = reinterpret_cast<uint32_t *>(&top.bit_of_state);
  for (int s = 0; s < {n}; ++s) {{
    for (int k = 0; k < {n}; k += 32) bit[k / 32] = k / 32 == s / 32 ? 1u << (s % 32) : 0u;
    for (int q = 0; q < {settings}; ++q, ++n) {{
      top.state = s;
      for (int k = 0; k < {bits}; k += 32)
        reinterpret_cast<uint32_t *>(&top.in)[k / 32] = rng() & ({bits} - k >= 32 ? ~0u : (1u << ({bits} - k)) - 1);
      top.eval();
      if (!top.same) {{ std::printf("state %d differs\\n", s); return 1; }}
    }}
  }}
  std::printf("%ld\\n", n); return 0;
}}
""", encoding="utf-8")
    cmd = ["verilator", "--cc", "--exe", "--build", "-Wno-fatal", "-Wno-lint", "-Wno-style", "-CFLAGS", "-O1", "--top-module", "both",
           "--Mdir", "obj", "both.v", "main.cpp"]
    r = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError(f"verilator failed on the two controllers; see {work}\n{(r.stdout + r.stderr)[-1500:]}")
    r = subprocess.run([str(work / "obj" / "Vboth")], capture_output=True, text=True, timeout=timeout)
    assert r.returncode == 0, r.stdout.strip() or r.stderr.strip()
    return int(r.stdout)
