# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Offline checks for archive and Office deliverable validation."""
import os
import tempfile
import unittest
import zipfile

import verify
from local_session import LocalSession


def write_zip(path, names):
  os.makedirs(os.path.dirname(path), exist_ok=True)
  with zipfile.ZipFile(path, "w") as archive:
    for name in names:
      body = "<root/>" if name.endswith((".xml", ".rels")) else "content"
      archive.writestr(name, body)


class OfficeFormatTests(unittest.IsolatedAsyncioTestCase):

  async def test_pptx_is_a_recognized_deliverable_and_needs_office_parts(self):
    spec = verify.spec_from_instruction(
        "Write `output/slides.pptx`.", "/app")
    self.assertEqual(spec["files"], ["/app/output/slides.pptx"])
    with tempfile.TemporaryDirectory() as d:
      path = os.path.join(d, "slides.pptx")
      write_zip(path, ["junk.txt"])
      gaps = await verify.check(
          LocalSession("x", d, quiet=True),
          {"files": [path], "dirs": [], "members": []},
      )
      self.assertTrue(any("standard Office parts" in gap for gap in gaps), gaps)

  async def test_valid_docx_xlsx_and_pptx_parts_pass(self):
    cases = {
        "a.docx": ["[Content_Types].xml", "word/document.xml"],
        "a.xlsx": ["[Content_Types].xml", "xl/workbook.xml"],
        "a.pptx": ["[Content_Types].xml", "ppt/presentation.xml"],
    }
    with tempfile.TemporaryDirectory() as d:
      for name, members in cases.items():
        path = os.path.join(d, name)
        write_zip(path, members)
        self.assertEqual(await verify.check(
            LocalSession("x", d, quiet=True),
            {"files": [path], "dirs": [], "members": []},
        ), [], name)

  async def test_zip_with_missing_named_member_still_reports_a_gap(self):
    with tempfile.TemporaryDirectory() as d:
      path = os.path.join(d, "submission.zip")
      write_zip(path, ["results.json"])
      gaps = await verify.check(
          LocalSession("x", d, quiet=True),
          {"files": [path], "dirs": [], "members": ["results.json", "report.md"]},
      )
      self.assertTrue(any("report.md" in gap for gap in gaps), gaps)

  async def test_malformed_office_xml_is_reported(self):
    with tempfile.TemporaryDirectory() as d:
      path = os.path.join(d, "broken.xlsx")
      with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "this is not XML")
        archive.writestr("xl/workbook.xml", "<root/>")
      gaps = await verify.check(
          LocalSession("x", d, quiet=True),
          {"files": [path], "dirs": [], "members": []},
      )
      self.assertTrue(any("malformed XML" in gap for gap in gaps), gaps)


if __name__ == "__main__":
  unittest.main()
