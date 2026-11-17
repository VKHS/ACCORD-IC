"""From a trained checkpoint to the frozen C_q10 contract.

``qparams`` and ``calibrate`` are NumPy only and tested; ``to_qonnx`` and ``finn_build`` need Brevitas,
QONNX and FINN and have not been executed in the environment this repository was written in.
"""
