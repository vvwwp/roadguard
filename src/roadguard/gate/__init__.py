"""M4 quality-gate aggregation."""

from roadguard.gate.dispositions import (
    DISPOSITION_SCHEMA_VERSION,
    GateDisposition,
    GateDispositionDocument,
    load_disposition_document,
)
from roadguard.gate.engine import (
    GATE_ENGINE_VERSION,
    GateDecision,
    GateFinding,
    GateSettings,
    evaluate_gate,
)
from roadguard.gate.runner import GATE_SCHEMA_VERSION, execute_gate, gate_result_id

__all__ = [
    "GATE_ENGINE_VERSION",
    "GATE_SCHEMA_VERSION",
    "DISPOSITION_SCHEMA_VERSION",
    "GateDecision",
    "GateFinding",
    "GateSettings",
    "GateDisposition",
    "GateDispositionDocument",
    "evaluate_gate",
    "execute_gate",
    "gate_result_id",
    "load_disposition_document",
]
