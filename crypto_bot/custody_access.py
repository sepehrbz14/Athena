"""No-fallback access adapters for future custody-governed workflows.

Existing development and frozen-input readers remain unchanged. Protected
Track A/Track B data must be opened through these adapters and the broker.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .data_custody import CustodyBroker, CustodyError, DatasetHandle


def open_track_b_research_dataset(*, broker: CustodyBroker, dataset_id: str,
                                  authorization: Mapping[str, Any],
                                  period_role: str) -> DatasetHandle:
    """Mandatory Track B read path; absent/failed broker never falls back to a path."""
    if not isinstance(broker, CustodyBroker):
        raise CustodyError("BROKER_REQUIRED", "Track B reads require the configured custody broker")
    return broker.open_dataset(track="track_b", dataset_id=dataset_id,
                               authorization=authorization, period_role=period_role)


def open_track_a_frozen_dataset(*, broker: CustodyBroker, dataset_id: str,
                                authorization: Mapping[str, Any],
                                readiness_gate: Callable[[], bool]) -> DatasetHandle:
    """Track A adapter requiring the existing frozen-workflow readiness gate.

    The real launcher must provide the callback wired to its unchanged frozen
    protocol/readiness implementation. This adapter does not invent readiness.
    """
    if not isinstance(broker, CustodyBroker):
        raise CustodyError("BROKER_REQUIRED", "Track A reads require the configured custody broker")
    if not callable(readiness_gate) or readiness_gate() is not True:
        raise CustodyError("TRACK_A_READINESS_REQUIRED", "the existing Track A readiness gate did not authorize access")
    return broker.open_dataset(track="track_a", dataset_id=dataset_id,
                               authorization=authorization,
                               period_role="track_a_frozen_evaluation")
