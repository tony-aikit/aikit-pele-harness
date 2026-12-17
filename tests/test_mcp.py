# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Offline tests for the task MCP gateway (no network or API key needed)."""
import asyncio
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import httpx2
import openai

os.environ.setdefault("MODEL_NAME", "test-model")
os.environ.setdefault("OPENAI_API_KEY", "not-a-real-key")

import serve  # noqa: E402
from local_session import LocalSession  # noqa: E402


class FakeMCP:
  """A tiny in-memory Streamable-HTTP MCP server for the gateway to call."""

  def __init__(self, tools, fail=False, page_size=100):
    self.tools = tools
    self.fail = fail
    self.page_size = page_size
    self.requests = []
    self.calls = []

  def respond(self, message, headers):
    self.requests.append((message.get("method"), message, dict(headers or {})))
    if self.fail:
      return {
          "status": 500, "headers": {}, "body": b"unavailable",
          "truncated": False,
      }
    method = message.get("method")
    if "id" not in message:  # a JSON-RPC notification
      return {"status": 202, "headers": {}, "body": b"", "truncated": False}
    if method == "initialize":
      result = {
          "protocolVersion": "2025-06-18",
          "capabilities": {},
          "serverInfo": {"name": "fake", "version": "1"},
      }
    elif method == "tools/list":
      cursor = int((message.get("params") or {}).get("cursor") or 0)
      page = self.tools[cursor:cursor + self.page_size]
      result = {"tools": page}
      if cursor + self.page_size < len(self.tools):
        result["nextCursor"] = str(cursor + self.page_size)
    elif method == "tools/call":
      params = message["params"]
      self.calls.append((params["name"], params.get("arguments")))
      result = {"content": [{
          "type": "text",
          "text": f"{params['name']}: "
                  f"{json.dumps(params.get('arguments') or {}, sort_keys=True)}",
      }]}
    else:
      result = {}
    return {
        "status": 200,
        "headers": {
            "Content-Type": "application/json",
            "Mcp-Session-Id": "session-1",
        },
        "body": json.dumps({
            "jsonrpc": "2.0", "id": message["id"], "result": result,
        }).encode(),
        "truncated": False,
    }


class FakeSession:
  def __init__(self, servers):
    self.mcp_servers = [
        {"name": url.rstrip("/").rsplit("/", 1)[-1], "url": url}
        for url in servers
    ]
    self.logs = []
    self.fakes = servers
    self.cancel = False

  async def log(self, text):
    self.logs.append(text)

  def time_left(self):
    return None

  async def http(self, url, method="POST", headers=None, body=b"", timeout_sec=120):
    if self.cancel:
      raise serve.taskbridge.Cancelled()
    if url not in self.fakes:
      raise AssertionError(f"unexpected URL {url}")
    return self.fakes[url].respond(json.loads(body), headers)


def tool_schema(name="lookup", description="Look up a document."):
  return {
      "name": name,
      "description": description,
      "inputSchema": {
          "type": "object",
          "properties": {"query": {"type": "string"}},
          "required": ["query"],
      },
  }


class MCPGatewayTests(unittest.IsolatedAsyncioTestCase):

  async def test_small_catalog_is_direct_and_calls_the_server(self):
    fake = FakeMCP([tool_schema()], page_size=1)
    session = FakeSession({"http://fake/docs": fake})
    gateway = serve.MCPGateway(session)
    prompt = await gateway.connect()
    self.assertEqual(gateway.mode, "direct")
    self.assertTrue(gateway.direct)
    self.assertIn("<server>__<tool>", prompt)
    self.assertEqual(len(gateway.tool_specs()), 1)
    self.assertEqual(gateway.tool_specs()[0]["function"]["name"], "docs__lookup")
    args = gateway.tool_specs()[0]["function"]["parameters"]
    self.assertEqual(args["required"], ["query"])

    out = await gateway.invoke("docs__lookup", {"query": "beam"})
    self.assertEqual(out, 'lookup: {"query": "beam"}')
    self.assertEqual(fake.calls, [("lookup", {"query": "beam"})])
    methods = [request[0] for request in fake.requests]
    self.assertEqual(methods[0], "initialize")
    self.assertIn("notifications/initialized", methods)
    self.assertIn("tools/list", methods)
    self.assertNotIn("mcp-session-id", fake.requests[0][2])
    self.assertEqual(
        fake.requests[1][2].get("Mcp-Session-Id"), "session-1")
    self.assertEqual(
        fake.requests[2][2].get("MCP-Protocol-Version"), "2025-06-18")

  async def test_mcp_names_are_sanitized_unique_and_at_most_64_chars(self):
    tools = [
        {"name": "read/file", "description": "a", "inputSchema": {}},
        {"name": "read file", "description": "b", "inputSchema": {}},
        {"name": "x" * 100, "description": "c", "inputSchema": {}},
    ]
    fake = FakeMCP(tools)
    session = FakeSession({"http://fake/a.b": fake})
    gateway = serve.MCPGateway(session)
    await gateway.connect()
    names = [spec["function"]["name"] for spec in gateway.tool_specs()]
    self.assertEqual(len(names), len(set(names)))
    self.assertTrue(all(len(name) <= 64 for name in names))
    self.assertIn("a_b__read_file", names)
    self.assertIn("a_b__read_file_2", names)

  async def test_large_catalog_uses_find_and_call_without_dumping_schemas(self):
    fake = FakeMCP([tool_schema("first", "Look up a document."),
                    tool_schema("second", "Find a supplier.")])
    session = FakeSession({"http://fake/docs": fake})
    gateway = serve.MCPGateway(session)
    with mock.patch.object(serve, "DIRECT_MCP_CHARS", 10):
      prompt = await gateway.connect()
    self.assertEqual(gateway.mode, "catalog")
    self.assertFalse(gateway.direct)
    self.assertIn("mcp_find", prompt)
    self.assertIn("docs__first", prompt)
    self.assertEqual(gateway.tool_specs(), serve.MCP_TOOLS)
    found = await gateway.invoke("mcp_find", {"query": "document"})
    self.assertIn("docs__first", found)
    self.assertIn('"query"', found)
    out = await gateway.invoke(
        "mcp_call",
        {"tool": "docs__second", "arguments": '{"query": "acme"}'},
    )
    self.assertEqual(out, 'second: {"query": "acme"}')
    self.assertEqual(fake.calls[-1], ("second", {"query": "acme"}))
    bad = await gateway.invoke("mcp_call", {"tool": "docs__missing"})
    self.assertTrue(bad.startswith("error:"))

  async def test_find_bounds_one_oversized_schema_without_a_clip_marker_in_json(self):
    huge = tool_schema()
    huge["inputSchema"]["properties"]["query"]["description"] = "x" * 30000
    session = FakeSession({"http://fake/docs": FakeMCP([huge])})
    gateway = serve.MCPGateway(session)
    with mock.patch.object(serve, "DIRECT_MCP_CHARS", 10):
      await gateway.connect()
    found = await gateway.invoke("mcp_find", {"query": "lookup"})
    self.assertLessEqual(len(found), serve.RESULT_CHARS)
    self.assertIn("schema truncated", found)
    self.assertNotIn("characters cut", found)

  async def test_failed_server_is_skipped_without_aborting_the_task(self):
    fake = FakeMCP([tool_schema()], fail=True)
    session = FakeSession({"http://fake/docs": fake})
    gateway = serve.MCPGateway(session)
    prompt = await gateway.connect()
    self.assertEqual(prompt, "")
    self.assertEqual(gateway.by_name, {})
    self.assertEqual(gateway.mode, "none")
    self.assertTrue(any("unavailable" in line for line in session.logs))

  async def test_stalled_discovery_is_bounded_and_cancel_is_not_swallowed(self):
    class SlowSession(FakeSession):
      async def http(self, *args, **kwargs):
        await asyncio.sleep(30)

    slow = SlowSession({"http://fake/docs": FakeMCP([tool_schema()])})
    gateway = serve.MCPGateway(slow)
    with mock.patch.object(serve, "MCP_CONNECT_SEC", 0.05):
      prompt = await gateway.connect()
    self.assertEqual(prompt, "")
    self.assertTrue(any("timed out" in line for line in slow.logs))

    fake = FakeMCP([tool_schema()])
    session = FakeSession({"http://fake/docs": fake})
    gateway = serve.MCPGateway(session)
    session.cancel = True
    with self.assertRaises(serve.taskbridge.Cancelled):
      await gateway.connect()

    session.cancel = False
    gateway = serve.MCPGateway(session)
    await gateway.connect()
    session.cancel = True
    with self.assertRaises(serve.taskbridge.Cancelled):
      await gateway.invoke("docs__lookup", {"query": "beam"})

  async def test_name_starting_with_a_digit_is_prefixed(self):
    session = FakeSession({"http://fake/3d": FakeMCP([tool_schema()])})
    gateway = serve.MCPGateway(session)
    await gateway.connect()
    self.assertEqual(
        [t["function"]["name"] for t in gateway.tool_specs()],
        ["_3d__lookup"],
    )

  async def test_mcp_tool_call_is_bounded_by_remaining_task_time(self):
    session = FakeSession({"http://fake/docs": FakeMCP([tool_schema()])})
    gateway = serve.MCPGateway(session)
    await gateway.connect()
    server = gateway.servers[0]

    async def stalled(*args):
      await asyncio.sleep(30)

    server.call = stalled
    session.time_left = lambda: 0.1
    found = await asyncio.wait_for(
        gateway.invoke("docs__lookup", {"query": "beam"}), timeout=2)
    self.assertIn("timed out", found)

  async def test_solve_offers_direct_mcp_tools_and_runs_them(self):
    class Message:
      def __init__(self, content=None, tool_calls=None):
        self.content, self.tool_calls = content, tool_calls

      def model_dump(self, exclude_none=True):
        out = {"role": "assistant"}
        if self.content is not None:
          out["content"] = self.content
        if self.tool_calls:
          out["tool_calls"] = self.tool_calls
        return out

    calls = [{
        "id": "call_1", "type": "function",
        "function": {
            "name": "docs__lookup",
            "arguments": json.dumps({"query": "beam"}),
        },
    }]
    script = [Message(tool_calls=calls), Message(content="Found it.")]
    requests = []

    async def create(**kwargs):
      sent = dict(kwargs)
      sent["messages"] = [dict(m) for m in kwargs["messages"]]
      requests.append(sent)
      message = script.pop(0)
      return SimpleNamespace(
          usage=None,
          choices=[SimpleNamespace(
              message=message,
              finish_reason="tool_calls" if message.tool_calls else "stop",
          )],
      )

    class MCPSession(LocalSession):
      async def http(self, url, method="POST", headers=None, body=b"",
                     timeout_sec=120):
        return fake.respond(json.loads(body), headers)

    fake = FakeMCP([tool_schema()])
    workdir = tempfile.mkdtemp(prefix="aikit-mcp-")
    session = MCPSession(
        "Write `output/report.md`.", workdir, timeout_sec=1200, quiet=True)
    session.mcp_servers = [{"name": "docs", "url": "http://fake/docs"}]
    saved = serve.client, serve.VERIFY, serve.MIN_INTERVAL, serve._sent
    serve.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    serve.VERIFY = False
    serve.MIN_INTERVAL = 0
    serve._sent.clear()
    try:
      result = await serve.solve(session)
    finally:
      serve.client, serve.VERIFY, serve.MIN_INTERVAL, serve._sent = saved
    self.assertEqual(result, "Found it.")
    self.assertEqual(len(requests), 2)
    offered = {t["function"]["name"] for t in requests[0]["tools"]}
    self.assertIn("docs__lookup", offered)
    self.assertIn("The task also offers its own tools",
                  requests[0]["messages"][0]["content"])
    self.assertEqual(fake.calls, [("lookup", {"query": "beam"})])
    self.assertIn('"query": "beam"', requests[1]["messages"][-1]["content"])

  async def test_solve_falls_back_to_catalog_when_direct_schema_is_rejected(self):
    class Message:
      def __init__(self, content=None, tool_calls=None):
        self.content, self.tool_calls = content, tool_calls

      def model_dump(self, exclude_none=True):
        out = {"role": "assistant"}
        if self.content is not None:
          out["content"] = self.content
        if self.tool_calls:
          out["tool_calls"] = self.tool_calls
        return out

    script = [
        Message(tool_calls=[{
            "id": "call_1", "type": "function",
            "function": {
                "name": "mcp_call",
                "arguments": json.dumps({
                    "tool": "docs__lookup", "arguments": {"query": "beam"},
                }),
            },
        }]),
        Message(content="Done after catalog call."),
    ]
    requests = []

    async def create(**kwargs):
      sent = dict(kwargs)
      sent["messages"] = [dict(m) for m in kwargs["messages"]]
      requests.append(sent)
      if len(requests) == 1:
        response = httpx2.Response(
            400, request=httpx2.Request("POST", "http://fake/v1/chat"))
        raise openai.BadRequestError(
            "invalid tool schema", response=response, body=None)
      message = script.pop(0)
      return SimpleNamespace(
          usage=None,
          choices=[SimpleNamespace(
              message=message,
              finish_reason="tool_calls" if message.tool_calls else "stop",
          )],
      )

    class MCPSession(LocalSession):
      async def http(self, url, method="POST", headers=None, body=b"",
                     timeout_sec=120):
        return fake.respond(json.loads(body), headers)

    fake = FakeMCP([tool_schema()])
    workdir = tempfile.mkdtemp(prefix="aikit-mcp-fallback-")
    session = MCPSession(
        "Write `output/report.md`.", workdir, timeout_sec=1200, quiet=True)
    session.mcp_servers = [{"name": "docs", "url": "http://fake/docs"}]
    saved = serve.client, serve.VERIFY, serve.MIN_INTERVAL, serve._sent
    serve.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    serve.VERIFY = False
    serve.MIN_INTERVAL = 0
    serve._sent.clear()
    try:
      result = await serve.solve(session)
    finally:
      serve.client, serve.VERIFY, serve.MIN_INTERVAL, serve._sent = saved
    self.assertEqual(result, "Done after catalog call.")
    self.assertEqual(len(requests), 3)
    names = [{t["function"]["name"] for t in request["tools"]}
             for request in requests]
    self.assertIn("docs__lookup", names[0])
    self.assertNotIn("docs__lookup", names[1])
    self.assertIn("mcp_call", names[1])
    self.assertIn("Call mcp_find", requests[1]["messages"][0]["content"])
    self.assertEqual(fake.calls, [("lookup", {"query": "beam"})])


if __name__ == "__main__":
  unittest.main()
