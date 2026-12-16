# CIFAR-100 GAT notebook on GNNACC

`notebooks/cifar100_gat_gnnacc_pl.ipynb` is the revision of the PL-18 notebook
(`planetoid_gat_unsigned-gatv1-CIFAR-100-three-layers-Copy1-latency-fine-tune----MobileNetV2-PL-18_GNNACC_PL_FIXED_v3`).
It keeps the model and the training recipe, uses GNNACC for the neighbour aggregation of every attention head
during evaluation, and records enough per epoch to tell a model problem from a hardware problem. Its code is in
`notebooks/gat_cifar.py`, tested by `tests/test_gnnacc_notebook.py`, which also runs the notebook end to end on
synthetic data with the emulated IP.

## Pipeline

![notebook data flow](figures/notebook_dataflow.svg)

*Figure 1. a: the feature cache, built once. b: one batch through the model; each of the 32 heads aggregates
on the PS (training, CPU evaluation) or on GNNACC (PL evaluation). c: what follows every epoch.*

| Stage | Details |
|---|---|
| Features | CIFAR-100 images resized to 128 × 128, ImageNet MobileNetV2 `features` (frozen), 4 × 4 × 1280 → 16 patches × 1280, PCA to 16 (fitted on 400 evenly spaced training images), cached as `[N, 16, 16]` float32 |
| Input quantiser | LSQ, 8 bit, one learned step per channel, started from the 0.2 % / 99.8 % quantiles of the training features |
| Graph | per image, each of the 16 patches linked to its 4 most cosine-similar patches (not itself): 64 edges per image, 1024 nodes and 4096 edges per batch of 64 images |
| Heads | 32 GAT heads, each `Wh = xq W` (16 × 16), `e_ij = LeakyReLU_0.2(a_lᵀ Wh_i + a_rᵀ Wh_j)`, α = softmax over the 4 edges of node i, `h_i = Σ_j α_ij Wh_j` + bias, ELU |
| Readout | concatenation (512), mean over each image's 16 nodes, plus the mean of xq (16) → MLP 528 → 512 → 256 (ReLU, dropout 0.3) → cosine classifier (learned scale, 20 at start) |
| Training | CPU path; AdamW (LSQ steps 1e-2, the rest 3e-3, weight decay 2e-4), cosine schedule to 5e-5 over `NUM_EPOCHS`, label smoothing 0.05, gradient clipping at 1.0 |

## The PL path

![PS and PL step by step](figures/ps_pl_sequence.svg)

*Figure 2. One evaluation batch with the PL path.*

The PL path changes one line of the model: instead of `h = index_add(alpha · Wh[dst])`, each head calls
`GATAggregatorPL.aggregate(Wh, alpha)`, which quantises `Wh` with a per-head scale `s = max|Wh| / QMAX` and α
with `round(α · QMAX)`, runs one GNNACC call with the identity as W (loaded once), and returns `y · s / QMAX`.
Everything before and after the aggregation is the same code on both paths, so the difference between the two
paths is the quantisation of `Wh` and α (ARCHITECTURE.md, Figure 5c gives its bound). With `verify=True` the
helper also computes the call with the bit-exact model and counts the output words that differ; with a correct
IP that count is 0.

![GAT rounding error against its bound](figures/gat_error.svg)

*Figure 3. The error of the PL path per node against the bound `s · (1/2 + d/2 + d/(2·QMAX))` for a node of degree
d, computed with the IP's arithmetic (`gat_pl.aggregate_reference`, equal to the emulated IP word for word) on
random `Wh` and softmax α (4 × 512 nodes per degree, f = 16, seed 20261216). Q = 1 cannot be used in this mode.*

## What changed from PL-18

| # | PL-18 | Revised | Why |
|---|---|---|---|
| N1 | `_ = acc.run_dense(...)`: the status was never read | every call is checked; an error raises, the epoch's PL accuracy is not reported and the error is logged | an error left the previous output in the buffer, which was then used as the result |
| N2 | `s_wh / 127`, `alpha · 127`: Q = 8 only | QMAX from the bitstream's Q (status word 1) | a Q = 4 or Q = 2 overlay saturated every value |
| N3 | `load_w = 1` for every head (with the uploaded kernel: 65 536 loader iterations each) | identity W loaded once per session | 32 × 65 536 iterations per batch spent reloading the same matrix |
| N4 | "val acc" measured on the CIFAR-100 **test** split, best epoch chosen on it | 50 images per class (5 000) held out of the training set; test evaluated once, with the selected checkpoint | the best of 128 test evaluations is an optimistic estimate |
| N5 | `NUM_EPOCHS = max(60, num_epochs)` with `num_epochs = 1000`: a 1000-epoch cosine schedule, stopped at 128 | `NUM_EPOCHS` as set; the schedule spans it | the learning rate had barely decayed when the run stopped |
| N6 | training cache exported through the augmenting transform: one frozen RandAugment draw per image; PCA fitted on augmented images | `CACHE_VARIANT = "clean"`: un-augmented training features (`"pl18"` reuses the old files) | training and test features came from different distributions, and a frozen draw is not augmentation |
| N7 | cells 14–32: an MNIST builder (raw), old overlay code, a PyG tutorial, a histogram of a buffer that no longer exists | removed | dead or failing code |
| N8 | nothing recorded besides loss and accuracy | per epoch: CPU and PL validation accuracy, PL probe (32 heads compared word by word with the model), IP errors, temperature, CPU clock, memory, load; checkpoints | the run below could not be diagnosed from its log |
| N9 | aggregation-only mode at any Q | Q = 1 refused | at Q = 1 the identity W becomes all +1 and every α becomes +1 |
| — | overlay failure: silent fall-back to the CPU | the notebook stops; `PL_BACKEND = "cpu"` runs without a PL on purpose | an experiment meant for the PL could run on the CPU unnoticed |
| — | kNN: top-(k+1), then drop the first column as "self" | diagonal masked, then top-k; vectorised over the batch | identical whenever no two similarities tie (tested); with a duplicated patch the old builder could keep the node as its own neighbour |
| — | `torch_geometric.global_mean_pool` | per-image mean in torch (tested equal) | one dependency less on the board |

## The recorded PL-18 run

![recorded run](figures/pl18_recorded_run.svg)

*Figure 4. The epochs printed by the uploaded PL-18 notebook (`notebooks/runs/pl18_v3_recorded_log.csv`, extracted
with `tools/notebook_log.py`). a: running training accuracy (CPU path) and the printed "val acc", which was the PL
path on the CIFAR-100 test split. b: minutes per training epoch. c: training loss. Dotted: between epochs 110 and
111.*

What the log shows:

* The printed accuracy rose from 0.252 (epoch 0) to 0.3254 (epoch 9) and stayed between 0.2915 and 0.3226 from
  epoch 10 to epoch 109.
  At epoch 110 it was 0.1469; at every epoch from 111 to 127 it was exactly 0.0100. Epoch 128 trained but printed
  no evaluation.
* 0.0100 is 100 of the 10 000 test images. CIFAR-100's test split has 100 images per class, so every epoch from
  111 on predicted one and the same class for every image.
* Training continued normally: loss 1.46 at epoch 109, 1.37 at epoch 128; running training accuracy 0.69 → 0.72.
  The model the CPU trains did not break.
* A training epoch took 10.2–10.5 min up to epoch 109, 11.3 min at epoch 110, and 27.2–28.7 min from epoch 111.
  Training never touches the PL, so the PS itself became about 2.7 times slower at the same time as the PL
  results went wrong.
* The calls the PL received were the same at every epoch: same shapes (N = 1024, E = 4096, f = 16), same buffers,
  same code path.

What follows from it, and what does not: nothing in the software changed at epoch 110, and two independent parts
of the system changed together, so a board-level cause behind both is the most economical explanation. One
candidate is temperature: a hot SoC would explain a throttled CPU clock, and a PL design whose timing was never
checked (the uploaded overlay build had no timing check) can start to compute wrong values when hot. Memory
pressure on the PS, a hung or corrupted AXI path, or the supply are others. The log cannot separate them: the
status words were not read, the CPU path was not evaluated, and nothing about the board was recorded. A constant
prediction needs PL outputs that dominate the features in the same way for every image, which corrupted or
saturated aggregation results would do.

The revised notebook records what would decide it in one run: `probe_mismatch_words` (a PL that computes wrong
values with status 0), `pl_error` (rejected calls, timeouts), `val_acc_cpu` next to `val_acc_pl`, and
`temp_max_c`, `cpu_mhz_min`, memory and load. The revised overlay build reports the design's setup and hold slack
and refuses a bitstream with negative slack (ultra96_overlay/README.md). Before the next long run it is worth
running `gnnacc_ultra96_sanity.ipynb` on the board at room temperature and again after an hour of load.

## Running it

| Setting | Default | |
|---|---|---|
| `PL_BACKEND` | `"board"` | `"emulated"`: bit-exact model of the IP, no board; `"cpu"`: no PL |
| `BITFILE` | `None` | the only `gnnacc_q*.bit` next to the notebook |
| `DATA` | `"cifar100"` | `"synthetic"`: class prototypes plus noise, no download (smoke test) |
| `CACHE_VARIANT` | `"clean"` | `"pl18"`: reuse the PL-18 cache files |
| `VAL_PER_CLASS` | 50 | 0: select on the test set as PL-18 did (then the test accuracy is optimistic) |
| `NUM_EPOCHS`, `BATCH_SIZE`, `HEADS`, `K_KNN` | 60, 64, 32, 4 | `BATCH_SIZE · 16` must not exceed the build's MAX_NODES |
| `PL_EVAL_EVERY` | 1 | PL validation every N epochs |
| `SELECT_ON` | `"cpu"` | `"pl"`: select the checkpoint on the PL validation accuracy |
| `RUN_DIR`, `RESUME`, `STOP_AFTER` | `runs/cifar100_gat_gnnacc`, True, −1 | checkpoints every epoch; `STOP_AFTER = e` stops after epoch e, a later run resumes |

Every setting can also be set as an environment variable `GNNACC_NB_<NAME>`. A resumed run must have the same
data, schedule and model settings as its checkpoint; otherwise it stops and says which differ.

Outputs in `RUN_DIR`: `log.csv` and `log.jsonl` (one row per epoch), `last.pt`, `best.pt`, `summary.json` (selected
epoch, test accuracy on both paths, the probe on a test batch, PL statistics, settings, board state) and
`curves.png` (loss, accuracies with PL faults marked, temperature, CPU clock).

On the board, copy the notebook with the overlay and the host files:

```bash
WITH_NOTEBOOK=1 gnnacc/tools/scp_overlay_and_driver_to_ultra96.sh gnnacc/ultra96_overlay/overlay_out_q8 \
    xilinx@192.168.3.1 /home/xilinx/jupyter_notebooks/gnnacc_q8
```

The `clean` cache is built on first use; on the Ultra96's CPU that takes hours. Set `CACHE_VARIANT = "pl18"` to
start from the PL-18 files instead.
