"""ACCORD-IC: contract-checked relation transactions for low-bit dynamic CNN-GNN inference.

Module map (equation / section numbers refer to the ASP-DAC '27 paper):

    arith       integer helpers shared by every layer (RNE shifts, saturation, CRC)
    config      anchor-design constants (Sec. 3, Table 4)
    contract    the frozen C_q10 manifest (Sec. 3)
    evidence    integer trunk -> canonical evidence (assumption A5)
    policy      exit test and degree LUT (Sec. 3, "Requests and committed degrees")
    certify     bit-plane intervals, closure, pruning, CA-ARCS (Sec. 4, Alg. 1, Lemma 1)
    rescue      omission-bounded 2 -> 1 rescue predicate (Eqs. 12-13)
    theory      closed forms of Lemmas 2-3, Propositions 1-2 and Corollary 1 (Sec. 5)
    checker     independent checker, sole grant source (Sec. 6, Table 2)
    gate        GCT, replay, messages, atomic Commit (Eqs. 2-3, Sec. 6)
    pipeline    one frame end to end, with fault injection (Fig. 1, Theorems 1-2)
    widths      word length of every signal of the relation path, derived from the contract
    stream      packet formats of the two HLS IPs (producer, checker), word for word
    pl          software model of the programmable logic: the two IPs and the queues between them
    shell       parameters of the RTL shell, guard band of the deadline, address map and reading of its probe
    driver      PS side: DMA and control (Sec. 7)
    regmap      AXI4-Lite register maps, from the headers Vitis HLS generates or of the open HLS flow
    virtual     a board made of the integer model: the driver runs on it without hardware
    sbe         the Stable Base Engine in integers: tables and forward pass (sbe_random: random tables, for tests)
    engine      the base engine as Verilog, folded and written for the tables of a network
    rtl         a board made of the Verilog of the accelerator, simulated with Verilator
    ultra96     the overlay of the Ultra96-V2 as the PS sees it: DMA, registers, memory; the board, and its simulation
    demo        the demonstration network (models/digits), the contracts of the C simulation and of the runs of the RTL
    tour        the guided tour behind ``python -m accord``
    model       the network: Stable Base Engine and relation path (Sec. 7)
    train       training recipe, penalties, bit allocation (Sec. 7)
    export      contract, calibration and engine tables from a trained model; QONNX and FINN entry points
    stats       paired tests and intervals (Sec. 7, Proposition 2, Table 6)
    measure     rail-energy and latency analysis (Sec. 7, "Measurement")
"""

__version__ = "0.1.0"
