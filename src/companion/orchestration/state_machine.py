from __future__ import annotations

from enum import StrEnum


class RuntimeState(StrEnum):
    IDLE = "IDLE"
    OBSERVING = "OBSERVING"
    EXPLORING = "EXPLORING"
    CONSOLIDATING = "CONSOLIDATING"
    RESPONDING = "RESPONDING"
    PAUSED = "PAUSED"
    ERROR = "ERROR"
