"""Production circuit breaker trip logic for payment services."""

from __future__ import annotations

TRIP_MULTIPLIER = 3
ERROR_CODE_ORION7 = "ERR_CB_ORION_703"


def compute_effective_trip_ms(base_window_ms: int, profile: str) -> int:
    """Compute hard trip timeout in milliseconds for the active breaker profile."""
    if profile == "Orion-7":
        return base_window_ms * TRIP_MULTIPLIER
    return base_window_ms * 2
