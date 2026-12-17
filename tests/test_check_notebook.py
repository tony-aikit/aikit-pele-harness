# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""The notebook checker must catch the failures it exists for."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import check_notebook  # noqa: E402


class CheckNotebook(unittest.TestCase):

  def _run(self, mutate):
    nb = json.load(open(os.path.join(ROOT, "notebooks", "colab_quickstart.ipynb")))
    mutate(nb)
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
      os.makedirs(os.path.join(d, "notebooks"))
      json.dump(nb, open(os.path.join(d, "notebooks", "colab_quickstart.ipynb"), "w"))
      os.chdir(d)
      try:
        return check_notebook.check("notebooks/colab_quickstart.ipynb")
      finally:
        os.chdir(cwd)

  def test_committed_notebook_is_clean(self):
    self.assertEqual(self._run(lambda nb: None), [])

  def test_secret_literal_is_rejected(self):
    def m(nb):
      nb["cells"][3]["source"].append("key = 'AIza" + "A" * 30 + "'\n")
    self.assertTrue(any("secret" in e for e in self._run(m)))

  def test_outputs_are_rejected(self):
    def m(nb):
      nb["cells"][1]["outputs"] = [{"output_type": "stream", "name": "stdout", "text": ["x"]}]
    self.assertTrue(any("outputs" in e for e in self._run(m)))

  def test_syntax_error_is_rejected(self):
    def m(nb):
      nb["cells"][4]["source"] = ["def broken(:\n"]
    self.assertTrue(any("syntax" in e for e in self._run(m)))

  def test_notebook_pins_match_requirements(self):
    with open(os.path.join(ROOT, "requirements.txt")) as fh:
      pins = [line.strip() for line in fh if "==" in line and not line.startswith("#")]
    with open(os.path.join(ROOT, "notebooks", "colab_quickstart.ipynb")) as fh:
      nb = json.load(fh)
    text = "\n".join("".join(c["source"]) for c in nb["cells"])
    for pin in pins:
      self.assertIn(pin, text)


if __name__ == "__main__":
  unittest.main()
