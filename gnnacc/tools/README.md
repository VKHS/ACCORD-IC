# GNNACC tools

Python 3 with NumPy (PyTorch Geometric only for loading a Planetoid dataset). Every tool has
`--help`; options are never abbreviated (`--data` is an error, not `--dataset_root`).

| Tool | What it does |
|---|---|
| `gnnacc_resources.py` | Block-RAM estimate of a build (`--max-nodes ... --qbits`) and loop iterations of one call (`--iterations`). Estimates from the source, labelled as such |
| `export_planetoid_cora.py` | Cora / CiteSeer / PubMed → GNNACC arrays: CSR of D^-1/2(A+I)D^-1/2, features projected to `--fin` and quantised, labels and masks, `meta.json` |
| `parse_hls_reports.py` | Clock, latency, interval and resources from `csynth.xml` (or the text report) of a Vitis work directory; `--csv` |
| `collect_sweep_resources.py` | One CSV from several work directories (`--work_dirs`) or CSVs (`--inputs`, `--glob`) |
| `inspect_hwh.py` | Is this `.hwh` loadable by PYNQ: processing system present, `gnnacc` instance with an address range. Exit 0 / 1 / 2 |
| `notebook_log.py` | Per-epoch log (loss, train acc, minutes, val acc) from a notebook's saved outputs → CSV, with chance-level and slow-epoch detection |
| `scp_overlay_and_driver_to_ultra96.sh` | Overlay pair + host-side files to the board (`DRY_RUN=1` prints the commands) |
| `scp_overlay_to_ultra96.sh` | Overlay pair only |
| `diagnose_overlay_issue.sh` | Tools on PATH, script permissions, packaged IP per Q, board files, `.bit`/`.hwh` pairs, handoff check, timing result |

## Resource and iteration model

```console
$ python3 gnnacc_resources.py --max-nodes 4096 --max-edges 65536 --max-f-in 1536
  ...
  total 489 of 432 BRAM18 on the ZU3EG (113.2%) -> DOES NOT FIT  [estimate]
$ python3 gnnacc_resources.py --iterations --nodes 1024 --edges 4096 --f-in 16 --f-out 16
original kernel, W and A loaded      103425 iterations  >=   1034.2 us at 100 MHz ...
this kernel, A loaded, W cached       25601 iterations  >=    256.0 us at 100 MHz ...
```

The block-RAM figure counts the five on-chip arrays, each bank at its cheapest BRAM18 aspect
ratio; C synthesis reports the real number (`parse_hls_reports.py`). The iteration count is what
the revision-1 kernel reports in its profile words (tests check the two agree); at one iteration
per clock it is a lower bound on the PL time of a call, before pipeline fill per loop, AXI
latency and PS overhead.

## Cora

```bash
python3 export_planetoid_cora.py --dataset Cora --out_dir datasets/cora_q8_f256 --qbits 8 --fin 256
```

Cora's 1433 bag-of-words features exceed `MAX_F_IN = 256` of the default build; they are
projected with a fixed random ±1 matrix (`--seed`) to `--fin` columns. `--raw_sparse` also writes
the raw features as CSR for a build with `MAX_F_IN >= 1433` (C simulation only on the ZU3EG, see
the estimate above). At Q ≤ 2 every stored edge becomes 1 (the normalisation weights are lost);
at Q = 1 a stored 0 would become +1 in the kernel, so the script never stores one.

## HLS reports

```bash
python3 parse_hls_reports.py --work_dir ../hls/gnnacc_q8 --csv gnnacc_q8_resources.csv
python3 collect_sweep_resources.py --work_dirs ../hls/gnnacc_q{1,2,4,8} --out sweep.csv
```

The kernel's loops have run-time bounds, so the latency in the report is `?` or follows the
`LOOP_TRIPCOUNT` hints: a bound for planning, not the latency of a call.

## Run logs

```bash
python3 notebook_log.py ../notebooks/cifar100_gat_gnnacc_pl.ipynb --csv run.csv
```

`../notebooks/runs/pl18_v3_recorded_log.csv` is the log of the uploaded PL-18 run extracted this
way; `../docs/NOTEBOOK.md` discusses it.
