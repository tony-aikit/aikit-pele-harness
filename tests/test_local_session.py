# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Offline tests for the Docker-free session and the beam-mini grader (no API key needed)."""
import asyncio
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tasks", "beam-mini"))

import local_session  # noqa: E402
import grader  # noqa: E402
import verify  # noqa: E402


class LocalSessionTests(unittest.TestCase):

  def test_exec_read_write(self):
    with tempfile.TemporaryDirectory() as d:
      s = local_session.LocalSession("x", d, quiet=True)
      run = asyncio.run
      self.assertEqual(run(s.write_file("output/a.txt", "hi")), 2)
      r = run(s.exec("cat output/a.txt; echo err >&2; exit 3"))
      self.assertEqual((r["exit_code"], r["output"]), (3, "hierr\n"))
      self.assertEqual(run(s.read_file("output/a.txt")), b"hi")
      self.assertTrue(run(s.exec("sleep 5", timeout_sec=1))["timed_out"])

  def test_verify_layer_runs_against_local_session(self):
    with tempfile.TemporaryDirectory() as d:
      text = open(os.path.join(ROOT, "tasks", "beam-mini", "instruction.md")).read().replace("{workdir}", d)
      spec = verify.spec_from_instruction(text, d)
      s = local_session.LocalSession(text, d, quiet=True)
      gaps = asyncio.run(verify.check(s, spec))
      self.assertTrue(any("results.json" in g for g in gaps), gaps)
      os.makedirs(os.path.join(d, "output"))
      for n in ("results.json", "report.md"):
        open(os.path.join(d, "output", n), "w").write("{}")
      self.assertEqual(asyncio.run(verify.check(s, spec)), [])


class GraderTests(unittest.TestCase):

  def test_reference_solution_scores_one(self):
    ref = grader.reference()
    with tempfile.TemporaryDirectory() as d:
      os.makedirs(os.path.join(d, "output"))
      json.dump(ref, open(os.path.join(d, "output", "results.json"), "w"))
      open(os.path.join(d, "output", "report.md"), "w").write("x" * 300)
      self.assertEqual(grader.grade(d)["score"], 1.0)

  def test_hand_checked_reactions(self):
    ref = grader.reference()
    self.assertAlmostEqual(ref["reaction_right_kN"], 355 / 6, places=3)
    self.assertAlmostEqual(ref["reaction_left_kN"] + ref["reaction_right_kN"], 110.0, places=6)


if __name__ == "__main__":
  unittest.main()
