# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Offline tests for the built-in container tools in serve.run_tool."""
import json
import os
import tempfile
import unittest

os.environ.setdefault("MODEL_NAME", "test-model")
os.environ.setdefault("OPENAI_API_KEY", "not-a-real-key")

import serve  # noqa: E402
from local_session import LocalSession  # noqa: E402


def call(name, **args):
  return {"name": name, "arguments": json.dumps(args)}


class BuiltinToolTests(unittest.IsolatedAsyncioTestCase):

  def test_tool_schemas_expose_optional_parameters(self):
    by_name = {t["function"]["name"]: t["function"] for t in serve.TOOLS}
    self.assertEqual(set(by_name), {"bash", "read_file", "write_file", "edit_file"})
    self.assertEqual(by_name["bash"]["parameters"]["required"], ["command"])
    self.assertIn("timeout_sec", by_name["bash"]["parameters"]["properties"])
    timeout = by_name["bash"]["parameters"]["properties"]["timeout_sec"]
    self.assertEqual((timeout["minimum"], timeout["maximum"]), (1, 600))
    self.assertEqual(
        by_name["write_file"]["parameters"]["required"], ["path", "content"])
    self.assertIn("append", by_name["write_file"]["parameters"]["properties"])
    self.assertEqual(
        by_name["edit_file"]["parameters"]["required"],
        ["path", "old_text", "new_text"],
    )

  async def test_write_append_read_and_edit(self):
    with tempfile.TemporaryDirectory() as d:
      session = LocalSession("x", d, quiet=True)
      out = await serve.run_tool(session, call(
          "write_file", path="out.txt", content="hello"))
      self.assertIn("wrote 5 bytes", out)
      out = await serve.run_tool(session, call(
          "write_file", path="out.txt", content=" world", append=True))
      self.assertIn("wrote 11 bytes", out)
      self.assertEqual(
          await serve.run_tool(session, call("read_file", path="out.txt")),
          "hello world",
      )
      out = await serve.run_tool(session, call(
          "edit_file", path="out.txt", old_text="world", new_text="there"))
      self.assertIn("replaced 1 occurrence", out)
      self.assertEqual(
          await serve.run_tool(session, call("read_file", path="out.txt")),
          "hello there",
      )

  async def test_edit_file_refuses_ambiguous_match_then_allows_replace_all(self):
    with tempfile.TemporaryDirectory() as d:
      session = LocalSession("x", d, quiet=True)
      await session.write_file("dupes.txt", "a a")
      error = await serve.run_tool(session, call(
          "edit_file", path="dupes.txt", old_text="a", new_text="b"))
      self.assertIn("occurs 2 times", error)
      self.assertEqual(await session.read_file("dupes.txt"), b"a a")
      out = await serve.run_tool(session, call(
          "edit_file", path="dupes.txt", old_text="a", new_text="b",
          replace_all=True))
      self.assertIn("replaced 2 occurrence", out)
      self.assertEqual(await session.read_file("dupes.txt"), b"b b")
      missing = await serve.run_tool(session, call(
          "edit_file", path="dupes.txt", old_text="zzz", new_text="x"))
      self.assertIn("was not found", missing)

  async def test_boolean_args_do_not_use_string_truthiness(self):
    with tempfile.TemporaryDirectory() as d:
      session = LocalSession("x", d, quiet=True)
      await session.write_file("text.txt", "a a")
      ambiguous = await serve.run_tool(session, call(
          "edit_file", path="text.txt", old_text="a", new_text="b",
          replace_all="false"))
      self.assertIn("occurs 2 times", ambiguous)
      self.assertEqual(await session.read_file("text.txt"), b"a a")
      out = await serve.run_tool(session, call(
          "write_file", path="text.txt", content="Z", append="false"))
      self.assertIn("wrote 1 bytes", out)
      self.assertEqual(await session.read_file("text.txt"), b"Z")
      bad = await serve.run_tool(session, call(
          "write_file", path="text.txt", content="Y", append="maybe"))
      self.assertIn("must be true or false", bad)
      self.assertEqual(await session.read_file("text.txt"), b"Z")

  async def test_binary_read_file_is_described_not_dumped(self):
    with tempfile.TemporaryDirectory() as d:
      session = LocalSession("x", d, quiet=True)
      await session.write_file("data.bin", b"abc\0def")
      out = await serve.run_tool(session, call("read_file", path="data.bin"))
      self.assertIn("binary file", out)
      self.assertNotIn("abc", out)

  async def test_bash_timeout_sec_is_validated_forwarded_and_capped(self):
    with tempfile.TemporaryDirectory() as d:
      session = LocalSession("x", d, quiet=True, timeout_sec=1200)
      seen = []
      original = session.exec

      async def exec_(command, timeout_sec=120):
        seen.append(timeout_sec)
        return await original(command, timeout_sec=timeout_sec)

      session.exec = exec_
      out = await serve.run_tool(session, call(
          "bash", command="true", timeout_sec=7))
      self.assertIn("exit code 0", out)
      self.assertEqual(seen[-1], 7)
      await serve.run_tool(session, call(
          "bash", command="true", timeout_sec=9999))
      self.assertEqual(seen[-1], 600)
      session.time_left = lambda: 300
      await serve.run_tool(session, call(
          "bash", command="true", timeout_sec=500))
      self.assertEqual(seen[-1], 60)
      self.assertIn("must be an integer", await serve.run_tool(
          session, call("bash", command="true", timeout_sec="nope")))
      self.assertIn("at least 1", await serve.run_tool(
          session, call("bash", command="true", timeout_sec=0)))


if __name__ == "__main__":
  unittest.main()
