"""Protocol interfaces for pluggable long-context reasoning engines."""

from __future__ import annotations

from typing import Protocol

from contextmax_gate.types import EngineResponse, PackedCorpus


class ReasoningEngine(Protocol):
    """Port for any long-context or local deterministic stub reasoning engine."""

    def ask(
        self,
        corpus: PackedCorpus,
        question: str,
        anchors: tuple[str, ...] = (),
    ) -> EngineResponse:
        """Reason over the packed corpus and return an untrusted EngineResponse."""
        ...
