from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from insight_mas.domain.models import AgentRole, TaskState


class BaseAgent(ABC):
    role: AgentRole

    @abstractmethod
    def run(self, state: TaskState) -> Any:
        """Execute this agent's bounded responsibility for the current task."""

