"""Power measured from outside the chip: the trace of an instrument, the marks that cut it into frames, and the reduction (hw/measure/README.md).

Every trace here is constructed, so its energy is known. None is a measurement."""
import importlib.util
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from accord import rtl as pl
from accord.measure import external, reduce
from accord.measure.rails import percentiles_of_histogram

ROOT = Path(__file__).resolve().parents[1]
RATE, IDLE = 1e6, 4.0                                             # samples per second, idle power in W


def recording(per_burst=(3, 4, 2), work=(1.0, 2.5), *, frame_s=150e-6, gap_s=5e-3, noise=0.0, seed=0, rails=1):
    """A trace of ``per_burst`` frames. The frames draw one of the powers in ``work`` above the idle one, in turn, so the energy of each is known (mJ)."""
    rng = np.random.default_rng(seed)
    at, windows, energy, burst, z = gap_s, [], [], [], []
    for b, n in enumerate(per_burst):
        a = at
        for k in range(n):
            length = frame_s * (1 + 0.2 * rng.random())
            w = work[len(energy) % len(work)]
            windows.append((at, at + length, w))
            energy.append(w * length * 1e3)
            burst.append(b)
            at += length
        z.append((a, at))
        at += gap_s
    t = np.arange(0, at, 1 / RATE)
    p, busy, frame = np.full(len(t), IDLE), np.zeros(len(t)), np.zeros(len(t))
    for a, e, w in windows:
        here = (t >= a) & (t < e)
        p[here] += w
        frame[t >= e] = 1 - frame[t >= e]
    for a, e in z:
        busy[(t >= a) & (t < e)] = 1
    say = lambda s: rng.normal(0, s, len(t)) if noise else 0.0     # noqa: E731
    trace = {"t": t, "busy": 1.8 * busy + say(0.05), "frame": 1.8 * frame + say(0.05)}
    share = np.array([0.7, 0.2, 0.1][:rails]) / sum([0.7, 0.2, 0.1][:rails])
    for r, (s, volt) in enumerate(zip(share, (12.0, 3.3, 1.2))):
        v = volt + 0.05 * np.sin(2e3 * t)                          # the voltage of a rail moves with the load
        trace[f"r{r}.v"], trace[f"r{r}.i"] = v, (s * p + say(noise)) / v
    bursts = dict(burst=np.array(burst), correct=np.array([k % 4 != 0 for k in range(len(burst))], dtype=int), stratum=np.zeros(len(burst), dtype=int),
                  t_start_s=np.array([a for a, _ in z]) - 20e-6, t_end_s=np.array([e for _, e in z]) + 50e-6)
    return trace, [f"r{r}" for r in range(rails)], bursts, np.array(energy)


@pytest.mark.parametrize("rails", [1, 3])
def test_the_energy_of_every_frame_comes_out_as_it_was_put_in(rails):
    trace, names, bursts, energy = recording(rails=rails)
    frames, power = external.records(trace, names, bursts)
    rep = reduce.reduce_run(frames, power)
    got = reduce.energy_per_frame(power["t_s"], power["p_w"], np.stack([frames["t_start_s"], frames["t_end_s"]], axis=1), power["p_idle_w"])
    assert got == pytest.approx(energy, rel=0.01) and rep["energy_mj_mean"] == pytest.approx(energy.mean(), rel=0.002)
    assert power["p_idle_w"] == pytest.approx(IDLE) and rep["power"]["rails"] == names and rep["power"]["source"] == "external instrument"
    assert list(frames["burst"]) == [0] * 3 + [1] * 4 + [2] * 2 and rep["top1"] == pytest.approx(6 / 9)
    assert 145 < power["samples_per_frame"] < 185 and power["idle_s"] == pytest.approx(4 * 5e-3 - 6e-3, abs=2e-4)


def test_noise_on_the_marks_and_on_the_rail_changes_little():
    trace, names, bursts, energy = recording(per_burst=(20,) * 6, noise=0.05, seed=3)
    frames, power = external.records(trace, names, bursts)
    rep = reduce.reduce_run(frames, power, n_boot=200)
    assert rep["energy_mj_mean"] == pytest.approx(energy.mean(), rel=0.01) and rep["intervals"]["bursts"] == 6
    est, lo, hi = rep["intervals"]["energy_mj_mean"]
    assert lo <= est <= hi and hi - lo < 0.05 * est


def test_an_edge_lies_where_the_line_passes_the_middle():
    t = np.arange(8.0)
    up, down = external.crossings(t, np.array([0, 0, 0.5, 1, 1, 0.75, 0, 0]))
    assert up == pytest.approx([2.0]) and down == pytest.approx([5 + 1 / 3])
    # a bounce between the two levels is no edge
    up, down = external.crossings(t, np.array([0, 0.55, 0.45, 0.55, 1, 0.45, 0.55, 1]))
    assert len(up) == 1 and len(down) == 0
    with pytest.raises(ValueError, match="never changes"):
        external.crossings(t, np.full(8, 1.8), "busy mark")


def test_without_the_second_mark_a_burst_is_divided_evenly():
    trace, names, bursts, energy = recording(per_burst=(4, 4))
    del trace["frame"]
    frames, power = external.records(trace, names, bursts)
    length = frames["t_end_s"] - frames["t_start_s"]
    assert length[:4] == pytest.approx(np.full(4, length[0])) and length[4:] == pytest.approx(np.full(4, length[4]))
    assert reduce.reduce_run(frames, power)["energy_mj_mean"] == pytest.approx(energy.mean(), rel=0.002)      # the mean over a burst is the same


def test_a_table_is_read_as_the_instrument_exports_it(tmp_path):
    want = {"t": [0.0, 0.001, 0.002, 0.003], "v": [12.0, 12.1, 11.9, 12.0], "d": [0.0, 1.0, 1.0, 0.0]}
    rows = list(zip(*want.values()))
    dot = "\n".join(",".join(f"{x:g}" for x in r) for r in rows)
    comma = "\n".join(";".join(f"{x:g}".replace(".", ",") for x in r) for r in rows)
    cases = {"plain.csv": ("t,v,d\n" + dot, ("t", "v", "d")),
             "units.csv": ("Model,X1000\nSample interval,0.001,s\n\nTIME,CH1,D0\ns,V,\n" + dot + "\n", ("TIME", "CH1", "D0")),
             "numbers.csv": (dot, ("1", "2", "3")),
             "trailing.csv": ("t,v,d,\n" + dot.replace("\n", ",\n") + ",", ("t", "v", "d")),
             "decimal_comma.csv": ("Zeit;Kanal 1;D0\n" + comma, ("Zeit", "Kanal 1", "D0")),
             "tabs.tsv": ("t\tv\td\n" + dot.replace(",", "\t"), ("t", "v", "d")),
             "mark.csv": ("\ufefft,v,d\r\n" + dot.replace("\n", "\r\n"), ("t", "v", "d"))}
    for name, (text, columns) in cases.items():
        (tmp_path / name).write_text(text, encoding="utf-8", newline="")
        got = external.read_trace(tmp_path / name, dict(zip(want, columns)))
        for k in want:
            assert got[k] == pytest.approx(want[k]), (name, k)
    np.savez(tmp_path / "trace.npz", **{k: np.array(v) for k, v in want.items()})
    assert external.read_trace(tmp_path / "trace.npz", {"x": "v"})["x"] == pytest.approx(want["v"])
    # milliseconds, and the volts of a shunt with its amplifier
    for name in ("plain.csv", "trace.npz"):
        got = external.read_trace(tmp_path / name, {"t": "t*1e-3", "i": "v*-0.5", "d": "d"})
        assert got["t"] == pytest.approx([0, 1e-6, 2e-6, 3e-6]) and got["i"] == pytest.approx(-0.5 * np.array(want["v"])) and got["d"] == pytest.approx(want["d"])
    assert external.scaled("a*b") == ("a*b", 1.0) and external.scaled("*2") == ("*2", 1.0)
    with pytest.raises(ValueError, match="no column 'CH9'"):
        external.read_trace(tmp_path / "plain.csv", {"v": "CH9"})
    with pytest.raises(ValueError, match="has no CH9"):
        external.read_trace(tmp_path / "trace.npz", {"v": "CH9"})
    (tmp_path / "words.csv").write_text("a,b\nno,numbers\n")
    with pytest.raises(ValueError, match="no table of numbers"):
        external.read_trace(tmp_path / "words.csv", {"v": "a"})


@pytest.mark.parametrize("wrong, says", [
    ("another number of bursts", "shows 3 bursts, the board has served 2"),
    ("a burst with another number of frames", "burst 1 held 5 frames, and the frame mark has 4 edges"),
    ("the trace of another run", "this is not the trace of this run"),
    ("cut off at the start", "begins or ends while the accelerator is at work"),
    ("cut off at the end", "begins or ends while the accelerator is at work"),
    ("no idle time", "no idle time"),
    ("the time runs back", "does not rise"),
    ("a current probe the wrong way round", "wrong sign"),
    ("no rail", "name at least one rail")])
def test_a_trace_that_does_not_fit_the_run_is_refused(wrong, says):
    trace, names, bursts, _ = recording()
    settle = 1e-3
    if wrong == "another number of bursts":
        bursts = {k: v[:7] if len(v) == 9 else v[:2] for k, v in bursts.items()}
    elif wrong == "a burst with another number of frames":
        bursts["burst"] = np.array([0] * 3 + [1] * 5 + [2])
    elif wrong == "the trace of another run":
        bursts["t_end_s"] = bursts["t_start_s"] + 0.5 * (bursts["t_end_s"] - bursts["t_start_s"])
    elif wrong.startswith("cut off"):
        k = np.flatnonzero(trace["busy"] > 1)
        cut = slice(k[50], None) if "start" in wrong else slice(None, k[-50])
        trace = {n: v[cut] for n, v in trace.items()}
    elif wrong == "no idle time":
        settle = 6e-3
    elif wrong == "the time runs back":
        trace["t"] = trace["t"].copy()
        trace["t"][100] = trace["t"][90]
    elif wrong == "a current probe the wrong way round":
        trace["r0.i"] = -trace["r0.i"]
    else:
        names = []
    with pytest.raises(ValueError, match=says):
        external.records(trace, names, bursts, settle_s=settle)


def test_percentiles_of_the_probe_are_never_optimistic():
    rng = np.random.default_rng(1)
    age = np.minimum(rng.gamma(40, 800, 5000).astype(int), 79_999)
    counts = np.bincount(age // 4096, minlength=20)
    q = percentiles_of_histogram(counts, 4096, int(age.max()))
    for level in (99.0, 99.9):
        true = np.percentile(age, level, method="higher")
        assert true <= q[level] <= true + 4096 and q[level] <= age.max()
    assert percentiles_of_histogram([0, 3, 0], 4096, 5000)[99.0] == 5000
    assert percentiles_of_histogram([99, 0, 1], 10, 25)[99.0] == 25                    # of a hundred frames the slowest, as numpy's 'higher' has it
    assert percentiles_of_histogram([100, 0, 1], 10, 25)[99.0] == 10
    with pytest.raises(ValueError):
        percentiles_of_histogram([0, 0], 4096, 0)


def test_in_a_burst_the_latencies_are_those_of_the_probe():
    trace, names, bursts, energy = recording()
    frames, power = external.records(trace, names, bursts)
    probe = dict(histogram=[0] * 7 + [8, 1] + [0] * 11, bin_cycles=4096, max_age=33_019)
    rep = reduce.reduce_run(frames, power, probe=probe)
    assert rep["latency_ms"]["p99"] == pytest.approx(33_019 / 200e6 * 1e3) == rep["latency_ms"]["longest"]
    assert rep["edp99_mj_ms"] == pytest.approx(rep["energy_mj_mean"] * rep["latency_ms"]["p99"])
    assert rep["frame_interval_ms"]["mean"] == pytest.approx(float(np.mean(frames["t_end_s"] - frames["t_start_s"])) * 1e3)
    assert set(rep["intervals"]) == {"level", "n_boot", "bursts", "strata", "energy_mj_mean"}


def test_the_runs_of_a_campaign_make_one_report(tmp_path):
    runs, energy = [], []
    for s in range(4):
        trace, names, bursts, e = recording(seed=s, work=(1.0 + s, 2.0 + s))
        trace["r0.i"] = trace["r0.i"] + 0.1 * s / trace["r0.v"]                    # another temperature, another idle power
        frames, power = external.records(trace, names, dict(bursts, stratum=np.full(9, s)))
        runs.append((frames, power, dict(histogram=[0] * 7 + [9] + [0] * 12, bin_cycles=4096, max_age=30_000 + s)))
        energy += list(e)
        (tmp_path / f"run{s}").mkdir()
        np.savez(tmp_path / f"run{s}" / "frames.npz", **frames)
        np.savez(tmp_path / f"run{s}" / "rails.npz", **power)
        (tmp_path / f"run{s}" / "probe.json").write_text(json.dumps(runs[-1][2]))
    frames, power, probe = reduce.combine(runs)
    rep = reduce.reduce_run(frames, power, probe=probe, n_boot=100)
    assert rep["frames"] == 36 and rep["intervals"]["bursts"] == 12 and rep["intervals"]["strata"] == 4
    assert rep["energy_mj_mean"] == pytest.approx(np.mean(energy), rel=0.002)
    assert rep["power"]["p_idle_w"] == pytest.approx([4.0, 4.1, 4.2, 4.3]) and probe["histogram"][7] == 36 and probe["max_age"] == 30_003
    # one run is itself, and the command line says the same
    assert reduce.combine(runs[:1]) is runs[0]
    folders = [x for s in range(4) for x in ("--run", str(tmp_path / f"run{s}"))]
    assert reduce.main([*folders, "--out", str(tmp_path / "all.json")]) == 0
    assert json.loads((tmp_path / "all.json").read_text())["energy_mj_mean"] == pytest.approx(rep["energy_mj_mean"])
    # what cannot be put together is refused
    other = (runs[1][0], dict(runs[1][1], rails=np.array(["5V"])), runs[1][2])
    with pytest.raises(ValueError, match="not measured on the same rails"):
        reduce.combine([runs[0], other])
    with pytest.raises(ValueError, match="some have none"):
        reduce.combine([runs[0], (*runs[1][:2], None)])
    with pytest.raises(ValueError, match="different bins"):
        reduce.combine([runs[0], (*runs[1][:2], dict(runs[1][2], bin_cycles=2048))])
    with pytest.raises(SystemExit):
        reduce.main(["--run", str(tmp_path / "run0"), "--frames", "x.npz"])


def test_designs_are_compared_on_the_same_rails_only(tmp_path, capsys):
    reports = {}
    for name, work, rail in (("ours", (1.0,), "12V"), ("control", (2.0,), "12V"), ("elsewhere", (2.0,), "5V")):
        trace, (r,), bursts, _ = recording(work=work)
        frames, power = external.records(trace, [r], bursts)
        np.savez(tmp_path / f"{name}_f.npz", **frames)
        np.savez(tmp_path / f"{name}_r.npz", **dict(power, rails=np.array([rail])))
        reports[name] = tmp_path / f"{name}.json"
        assert reduce.main(["--frames", str(tmp_path / f"{name}_f.npz"), "--rails", str(tmp_path / f"{name}_r.npz"), "--out", str(reports[name])]) == 0
    ours = ["--frames", str(tmp_path / "ours_f.npz"), "--rails", str(tmp_path / "ours_r.npz"), "--out", str(tmp_path / "x.json")]
    assert reduce.main([*ours, "--against", str(reports["control"])]) == 0
    got = json.loads((tmp_path / "x.json").read_text())["against"]
    assert got["rails"] == ["12V"] and got["energy_reduction_pct"] == pytest.approx(50, abs=0.1) and got["edp99_reduction_pct"] == pytest.approx(50, abs=0.1)
    assert reduce.main([*ours, "--against", str(reports["elsewhere"])]) == 1
    assert "not measured on the same rails" in capsys.readouterr().err
    with pytest.raises(ValueError, match="unknown"):
        reduce.matched({}, {})                                   # reports that do not say where their power comes from


class Board:
    """A board that answers at once."""

    def __init__(self, about):
        self.about, self.cleared, self.served = about, 0, 0

    def driver(self):
        return self

    def start(self):
        pass

    def clear_probe(self):
        self.cleared, self.served = self.cleared + 1, 0

    def classify(self, images):
        self.served += len(images)
        return [dict(z=np.eye(10, dtype=int)[int(x.flat[0])]) for x in images]

    def counters(self):
        return {"frames": self.served}

    def probe(self):
        return dict(histogram=[self.served], bin_cycles=4096, max_age=4000)


@pytest.fixture
def campaign(tmp_path):
    spec = importlib.util.spec_from_file_location("campaign", ROOT / "hw" / "measure" / "run_campaign.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    labels = np.arange(12) % 10
    images = np.zeros((12, 32, 32, 3), dtype=np.uint8)
    images[:, 0, 0, 0] = labels
    images[3, 0, 0, 0] = 9                                         # the board will get this one wrong
    np.savez(tmp_path / "images.npz", images=images, labels=labels)
    mod.common = ["--board", "board", "--images", str(tmp_path / "images.npz"), "--out", str(tmp_path / "run"), "--idle-s", "0.02", "--gap-s", "0.002"]
    return mod


def test_the_campaign_gives_the_instrument_something_to_record(campaign, tmp_path):
    board = Board({"clock_mhz": 200, "marker": True})
    campaign.Ultra96 = lambda folder: board
    assert campaign.main([*campaign.common, "--bursts", "5", "--burst-frames", "4", "--stratum", "2"]) == 0
    files = {f.name for f in (tmp_path / "run").iterdir()}
    assert files == {"bursts.npz", "counters.json", "probe.json"}         # and no power: that is the instrument's
    with np.load(tmp_path / "run" / "bursts.npz") as f:
        got = {k: f[k] for k in f.files}
    assert list(got["burst"]) == [b for b in range(5) for _ in range(4)] and set(got["stratum"]) == {2}
    assert got["correct"].sum() == 18 and np.all(got["t_end_s"] > got["t_start_s"]) and len(got["t_start_s"]) == 5
    assert np.all(np.diff(got["t_start_s"]) >= 0.002) and board.cleared == 1 and board.served == 20


def test_the_campaign_asks_for_the_marks(campaign, tmp_path, capsys):
    campaign.Ultra96 = lambda folder: Board({"clock_mhz": 200})
    assert campaign.main([*campaign.common, "--bursts", "1"]) == 1
    assert "ACCORD_MARKER=1 make overlay" in capsys.readouterr().err and not (tmp_path / "run").exists()


def test_the_sensors_of_the_board_give_a_rough_look_that_says_what_it_is(campaign, tmp_path, monkeypatch):
    power = types.SimpleNamespace(power=types.SimpleNamespace(read=lambda: 2.5))
    monkeypatch.setitem(sys.modules, "pynq", types.SimpleNamespace(get_rails=lambda: {"5V": power, "INT": power}))
    campaign.Ultra96 = lambda folder: Board({"clock_mhz": 200})
    assert campaign.main([*campaign.common, "--rails", "5V", "INT", "--bursts", "3", "--burst-frames", "4"]) == 0
    with np.load(tmp_path / "run" / "rails.npz") as f, np.load(tmp_path / "run" / "frames.npz") as g:
        rails, frames = {k: f[k] for k in f.files}, {k: g[k] for k in g.files}
    assert rails["p_idle_w"] == pytest.approx(5.0) and rails["p_w"] == pytest.approx(np.full(len(rails["p_w"]), 5.0))
    rep = reduce.reduce_run(frames, rails, n_boot=10)
    assert rep["power"]["source"] == "sensors on the board" and rep["energy_mj_mean"] == pytest.approx(0, abs=1e-9)


def test_the_command_line_takes_a_trace_and_the_folder_of_a_run(tmp_path, capsys):
    trace, _, bursts, energy = recording(per_burst=(3, 3))
    np.savez(tmp_path / "bursts.npz", **bursts)
    table = np.stack([trace[k] for k in ("t", "r0.v", "r0.i", "busy", "frame")] + [trace["r0.v"] * trace["r0.i"]], axis=1)
    np.savetxt(tmp_path / "trace.csv", table, fmt="%.8g", delimiter=",", header="t,v,i,d0,d1,p", comments="")
    common = ["--trace", str(tmp_path / "trace.csv"), "--time", "t", "--busy", "d0", "--frame", "d1", "--run", str(tmp_path)]
    for rail in ("12V=v,i", "12V=p"):
        assert external.main([*common, "--rail", rail]) == 0
        assert json.loads(capsys.readouterr().out)["frames"] == 6
        assert reduce.main(["--run", str(tmp_path)]) == 0
        assert json.loads(capsys.readouterr().out)["energy_mj_mean"] == pytest.approx(energy.mean(), rel=0.002)
    assert external.main([*common, "--rail", "12V=v,nothing"]) == 1 and "no column 'nothing'" in capsys.readouterr().err
    for bad in ("12V", "=v,i", "12V=v,i,p"):
        with pytest.raises(SystemExit):
            external.main([*common, "--rail", bad])
    # a slow instrument is told what it can say
    slow = table[::40]
    np.savetxt(tmp_path / "trace.csv", slow, fmt="%.8g", delimiter=",", header="t,v,i,d0,d1,p", comments="")
    assert external.main([*common, "--rail", "12V=p"]) == 0 and "fewer than ten samples" in capsys.readouterr().err


@pytest.mark.skipif(bool(pl.missing()), reason="needs Verilator")
def test_the_whole_way_with_the_marks_of_the_simulated_overlay(tmp_path):
    """hw/measure/rehearse.py: the campaign script, the marks beside the RTL of the overlay, and an instrument whose power is invented."""
    spec = importlib.util.spec_from_file_location("rehearse", ROOT / "hw" / "measure" / "rehearse.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    r = mod.rehearse(tmp_path, bursts=2, frames=6)
    assert r["found_mj"] == pytest.approx(r["put_in_mj"], rel=0.005)
    rep = r["report"]
    assert rep["frames"] == 12 and rep["intervals"]["bursts"] == 2 and rep["power"]["rails"] == ["12V"]
    probe = json.loads((tmp_path / "probe.json").read_text())
    assert sum(probe["histogram"]) == 12 and rep["latency_ms"]["longest"] == pytest.approx(probe["max_age"] / 200e3)
    assert rep["frame_interval_ms"]["mean"] < rep["latency_ms"]["p99"]                # the frames overlap
    assert r["marks"] == json.loads(mod.RECORD.read_text())                           # what docs/figures draws them from
