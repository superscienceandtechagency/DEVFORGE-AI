from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from devforge_api.models import AgentAvailability
from devforge_api.store import Store


class AgentRuntime(Protocol):
    def availability(self) -> AgentAvailability: ...


@dataclass(frozen=True)
class OpenHandsRuntime:
    """Expose task admission only while the dedicated worker is reporting healthy."""

    store: Store

    def availability(self) -> AgentAvailability:
        if self.store.worker_is_available():
            return AgentAvailability(
                available=True,
                provider="OpenHands",
                model="qwen2.5-coder:7b",
            )
        return AgentAvailability(
            available=False,
            provider="OpenHands",
            model="qwen2.5-coder:7b",
            reason=(
                "The dedicated OpenHands worker is not reporting a fresh healthy "
                "heartbeat. Task submission is unavailable until the worker starts."
            ),
        )
