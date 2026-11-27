"""Evaluation: golden datasets, three layers, judge calibration, the gate.

Everything here calls the model through `Provider`, so the judge runs on the same
providers as the tutor, is costed and traced like any call, and runs on the fake
provider in tests. See docs/design.md §5.1.
"""

from assembler.evals.calibration import Calibration, DimensionCalibration, calibrate, kappa
from assembler.evals.gate import GateCheck, GateReport, Thresholds, gate, load_thresholds
from assembler.evals.golden import (
    GoldenItem,
    GoldenSet,
    Label,
    Labels,
    RetrievalItem,
    load_golden,
    load_labels,
)
from assembler.evals.judge import Judge, Verdict
from assembler.evals.layers import LayerScore
from assembler.evals.suite import LAYERS, EvalRun, EvalSuite, ItemResult, RunSummary

__all__ = [
    "LAYERS",
    "Calibration",
    "DimensionCalibration",
    "EvalRun",
    "EvalSuite",
    "GateCheck",
    "GateReport",
    "GoldenItem",
    "GoldenSet",
    "ItemResult",
    "Judge",
    "Label",
    "Labels",
    "LayerScore",
    "RetrievalItem",
    "RunSummary",
    "Thresholds",
    "Verdict",
    "calibrate",
    "gate",
    "kappa",
    "load_golden",
    "load_labels",
    "load_thresholds",
]
