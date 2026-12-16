# CIFAR-100 GAT with GNNACC aggregation

| File | |
|---|---|
| `cifar100_gat_gnnacc_pl.ipynb` | The revised PL-18 notebook: 32-head GAT on cached MobileNetV2 patch features, neighbour aggregation on GNNACC, held-out validation, per-epoch PL check and board-health log, checkpoints |
| `gat_cifar.py` | Its model, graph, data, evaluation and plotting code (importable, tested in `tests/test_gnnacc_notebook.py`) |
| `runs/pl18_v3_recorded_log.csv` | Per-epoch log of the uploaded PL-18 run (extracted from its saved outputs with `tools/notebook_log.py`) |

On the board: `WITH_NOTEBOOK=1 tools/scp_overlay_and_driver_to_ultra96.sh ...` copies the notebook, its module and
the host-side files next to the overlay. On a PC: `PL_BACKEND = "emulated"` (bit-exact model of the IP) and
`DATA = "synthetic"` run it without a board or a download:

```bash
GNNACC_NB_PL_BACKEND=emulated GNNACC_NB_DATA=synthetic GNNACC_NB_NUM_EPOCHS=3 \
    jupyter nbconvert --to notebook --execute cifar100_gat_gnnacc_pl.ipynb --output /tmp/smoke.ipynb
```

`../docs/NOTEBOOK.md` explains the pipeline, every change from PL-18 and the recorded run.
