"""M5 deterministic synthetic-fault generation."""

from roadguard.faults.injector import (
    FAULT_CATALOG,
    FAULT_INJECTION_SCHEMA_VERSION,
    FAULT_INJECTOR_VERSION,
    FaultRecord,
    FaultSettings,
    FaultType,
    inject_faults,
)

__all__ = [
    "FAULT_CATALOG",
    "FAULT_INJECTION_SCHEMA_VERSION",
    "FAULT_INJECTOR_VERSION",
    "FaultRecord",
    "FaultSettings",
    "FaultType",
    "inject_faults",
]
