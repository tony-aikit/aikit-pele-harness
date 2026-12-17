# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""The maintainer report must show the verified 8-task goal, not the stale 6-task one."""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import maintainer_status  # noqa: E402


class MaintainerStatusTests(unittest.TestCase):

    def test_goal_matches_the_verified_eight_task_summary(self):
        with open(os.path.join(ROOT, "maintainer", "goal.json")) as fh:
            goal = json.load(fh)
        with open(os.path.join(ROOT, "results", "summary.json")) as fh:
            summary = json.load(fh)
        agg = summary["aggregates"]["eight_tasks_n1"]
        m = goal["metrics"]["eight_task_average"]
        self.assertEqual(m["n_tasks"], 8)
        self.assertEqual(m["baseline_arm"], round(agg["baseline_mean"], 3))
        self.assertEqual(m["current_harness"], round(agg["harness_mean"], 3))
        self.assertEqual(m["target"], round(agg["baseline_mean"] + m["target_min_gain"], 3))
        self.assertEqual(goal["metrics"]["cost_proxy_vs_baseline"]["current_delta_pct"],
                         agg["cost_proxy_delta_pct"])
        self.assertNotIn("six_task_average", goal["metrics"])

    def test_report_prints_eight_task_numbers_and_checkpoint_status(self):
        with mock.patch.object(maintainer_status, "gh", return_value=None):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = maintainer_status.main()
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("Eight-task average", out)
        self.assertIn("0.312", out)
        self.assertIn("0.326", out)
        self.assertIn("0.362", out)
        self.assertNotIn("six-task", out.lower())
        self.assertIn("2027-01-05", out)
        self.assertIn("status: missed", out)


if __name__ == "__main__":
    unittest.main()
