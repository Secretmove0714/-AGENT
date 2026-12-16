from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from insight_mas.__main__ import main
from insight_mas.config import RuntimeConfig
from tests.support import PROJECT_ROOT, build_test_runtime


class CliTests(unittest.TestCase):
    def test_cli_returns_json_task_state(self) -> None:
        runtime, _executor = build_test_runtime(
            RuntimeConfig.for_project(PROJECT_ROOT)
        )
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch("insight_mas.__main__.build_runtime", return_value=runtime),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            exit_code = main(
                [
                    "ask",
                    "按地区统计销售额，并给出占比",
                    "--json",
                ]
            )
        self.assertEqual(exit_code, 0, stderr.getvalue())
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["status"], "completed")
        self.assertIn("分析报告", payload["report"]["markdown"])
        self.assertTrue(payload["review"]["passed"])


if __name__ == "__main__":
    unittest.main()

