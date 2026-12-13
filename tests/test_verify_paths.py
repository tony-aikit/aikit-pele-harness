# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Unit tests for deliverable-path extraction in verify.spec_from_instruction.

Regression for the spurious `/filesystem/output/submission.zip`: instructions
name the deliverable both absolutely (`/filesystem/<task_dir>/output/...`) and
relatively (`output/...`), and the relative form was joined to the container
workdir `/filesystem` instead of the task folder.
"""
import glob
import os
import re
import unittest

import verify

# Set PLE_DEV_TASKS to your own download of the competition dev tasks (gated dataset;
# not redistributed here). Without it the dev-task cases are skipped.
TASKS = os.environ.get("PLE_DEV_TASKS", "")


def _instr(task):
  with open(os.path.join(TASKS, task, "instruction.md")) as fh:
    return fh.read()


@unittest.skipUnless(os.path.isdir(TASKS), "competition dev tasks not downloaded (gated dataset)")
class RelativeOutputResolvesToTaskDir(unittest.TestCase):

  def test_foundation_strategy(self):
    spec = verify.spec_from_instruction(_instr("foundation-strategy"), "/filesystem")
    self.assertEqual(spec["files"], ["/filesystem/dc_structural__foundation_strategy__blind/output/submission.zip"])

  def test_wind_diaphragm_shear(self):
    spec = verify.spec_from_instruction(_instr("wind-diaphragm-shear"), "/filesystem")
    self.assertEqual(spec["files"], ["/filesystem/final_batch4__structural_task5_wind_diaphragm_shear__blind/output/submission.zip"])

  def test_data_hall_relative_only_uses_container_workdir(self):
    wd = "/app/files/dc_model__hall_seed000_d000__mep_routing"
    spec = verify.spec_from_instruction(_instr("data-hall-mep-routing"), wd)
    self.assertEqual(sorted(spec["files"]), sorted([
        wd + "/output/solution.py", wd + "/output/model.ifc", wd + "/output/reconciliation.json"]))

  def test_output_dir_only_tasks_unchanged(self):
    for task in ("fire-test-validation-memo", "landscape-sheet-revision"):
      spec = verify.spec_from_instruction(_instr(task), "/app/files")
      self.assertEqual(spec["files"], [])
      self.assertEqual(spec["dirs"], ["/app/files/output/"])

  @unittest.skipUnless(os.path.isdir(TASKS), "dev tasks not downloaded")
  def test_relative_output_never_resolves_beside_a_deeper_absolute_deliverable(self):
    """For every dev task: if the instruction names an absolute `.../X/output/F`,
    no extracted file may be the same `output/F` under a parent of X."""
    checked = 0
    for f in sorted(glob.glob(os.path.join(TASKS, "*", "instruction.md"))):
      text = open(f).read()
      absolute = set(re.findall(r"(/[\w./-]+/output/[\w.-]+\.(?:%s))\b" % verify.EXTS, text))
      for wd in ("/filesystem", "/app/files"):
        for p in verify.spec_from_instruction(text, wd)["files"]:
          checked += 1
          if "/output/" not in p:
            continue
          parent, tail = p.split("/output/", 1)
          for a in absolute:
            a_parent = a.split("/output/", 1)[0]
            if a.endswith("/output/" + tail) and a_parent.startswith(parent.rstrip("/") + "/"):
              self.fail(f"{f}: spurious {p}; instruction names {a} (workdir {wd})")
    self.assertGreater(checked, 0)



class PathEquivalenceNotBasename(unittest.TestCase):
  """Studio review (W3): dedupe must compare the full relative path under
  output/, never the bare basename, and must not invent a task folder."""

  def test_different_subpath_same_basename_is_kept(self):
    text = ("You are working in `/filesystem/taskA`.\n"
            "Write `/filesystem/taskA/output/submission.zip`.\n"
            "Also write `output/archive/submission.zip`.")
    spec = verify.spec_from_instruction(text, "/filesystem")
    self.assertEqual(spec["files"], ["/filesystem/taskA/output/submission.zip",
                                     "/filesystem/taskA/output/archive/submission.zip"])

  def test_relative_only_with_named_task_dir(self):
    text = "You are working in `/filesystem/taskB`. Write `output/submission.zip`."
    spec = verify.spec_from_instruction(text, "/filesystem")
    self.assertEqual(spec["files"], ["/filesystem/taskB/output/submission.zip"])

  def test_relative_only_without_named_task_dir_uses_workdir(self):
    spec = verify.spec_from_instruction("Write `output/model.ifc`.", "/app/files/hall")
    self.assertEqual(spec["files"], ["/app/files/hall/output/model.ifc"])

  def test_named_task_dir_outside_workdir_is_ignored(self):
    text = "You are working in `/elsewhere/taskC`. Write `output/submission.zip`."
    spec = verify.spec_from_instruction(text, "/filesystem")
    self.assertEqual(spec["files"], ["/filesystem/output/submission.zip"])


if __name__ == "__main__":
  unittest.main()
