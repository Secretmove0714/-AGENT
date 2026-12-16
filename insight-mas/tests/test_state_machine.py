from __future__ import annotations

import unittest

from insight_mas.domain.errors import InvalidTransitionError
from insight_mas.domain.models import TaskStatus
from insight_mas.orchestration.state_machine import transition_status


class StateMachineTests(unittest.TestCase):
    def test_happy_path_is_legal(self) -> None:
        path = [
            TaskStatus.RECEIVED,
            TaskStatus.PLANNING,
            TaskStatus.DISCOVERING,
            TaskStatus.QUERYING,
            TaskStatus.ANALYZING,
            TaskStatus.VISUALIZING,
            TaskStatus.REVIEWING,
            TaskStatus.REPORTING,
            TaskStatus.COMPLETED,
        ]
        for current, target in zip(path, path[1:]):
            self.assertEqual(transition_status(current, target), target)

    def test_repair_and_clarification_branches_are_legal(self) -> None:
        self.assertEqual(
            transition_status(TaskStatus.REVIEWING, TaskStatus.REPAIRING),
            TaskStatus.REPAIRING,
        )
        self.assertEqual(
            transition_status(TaskStatus.REPAIRING, TaskStatus.QUERYING),
            TaskStatus.QUERYING,
        )
        self.assertEqual(
            transition_status(TaskStatus.NEEDS_CLARIFICATION, TaskStatus.PLANNING),
            TaskStatus.PLANNING,
        )

    def test_terminal_state_cannot_restart(self) -> None:
        with self.assertRaises(InvalidTransitionError):
            transition_status(TaskStatus.COMPLETED, TaskStatus.PLANNING)
        with self.assertRaises(InvalidTransitionError):
            transition_status(TaskStatus.QUERYING, TaskStatus.REPORTING)


if __name__ == "__main__":
    unittest.main()

