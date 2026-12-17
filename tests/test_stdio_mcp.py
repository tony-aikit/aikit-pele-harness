# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Offline tests for stdio MCP servers in the gateway and the local session."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("MODEL_NAME", "test-model")
os.environ.setdefault("OPENAI_API_KEY", "not-a-real-key")

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import run_local  # noqa: E402
import serve  # noqa: E402
from local_session import LocalSession  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcp_stdio_fixture.py")


def server_spec(name="fixture", *extra):
    return {"name": name, "command": sys.executable,
            "args": [FIXTURE, *extra]}


def process_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


async def wait_gone(pid, attempts=100):
    for _ in range(attempts):
        if not process_exists(pid):
            return True
        await asyncio.sleep(0.05)
    return False


def read_pid(path):
    for _ in range(200):
        try:
            with open(path) as fh:
                data = fh.read().strip()
            if data:
                return int(data)
        except OSError:
            pass
        import time
        time.sleep(0.02)
    raise AssertionError(f"fixture never wrote PID file {path}")


class StdioMCPTests(unittest.IsolatedAsyncioTestCase):

    async def test_discovers_and_calls_tools_then_reaps_process(self):
        with tempfile.TemporaryDirectory() as d:
            session = LocalSession("x", d, quiet=True, mcp_servers=[server_spec()])
            gateway = serve.MCPGateway(session)
            try:
                prompt = await gateway.connect()
                self.assertEqual(gateway.mode, "direct")
                self.assertIn("<server>__<tool>", prompt)
                names = [t["function"]["name"] for t in gateway.tool_specs()]
                self.assertEqual(names, ["fixture__lookup", "fixture__add"])
                self.assertEqual(await gateway.invoke("fixture__lookup", {"query": "beam"}),
                                 '{"query": "beam"}')
                self.assertEqual(await gateway.invoke("fixture__add", {"a": 2, "b": 3}), "5")
                proc = gateway.servers[0].proc
                pid = proc.pid
                self.assertTrue(process_exists(pid))
            finally:
                await gateway.close()
            self.assertTrue(await wait_gone(pid))
            self.assertEqual(gateway.servers, [])

    async def test_crashing_stdio_server_is_skipped_and_others_still_work(self):
        with tempfile.TemporaryDirectory() as d:
            session = LocalSession(
                "x", d, quiet=True,
                mcp_servers=[server_spec("bad", "--mode", "crash-on-init"),
                             server_spec("good")])
            gateway = serve.MCPGateway(session)
            try:
                await gateway.connect()
                self.assertEqual(gateway.mode, "direct")
                names = [t["function"]["name"] for t in gateway.tool_specs()]
                self.assertIn("good__lookup", names)
                self.assertFalse(any(name.startswith("bad__") for name in names))
                self.assertTrue(any("bad unavailable" in line for line in d_logs(session)))
                self.assertEqual(await gateway.invoke("good__add", {"a": 4, "b": 5}), "9")
            finally:
                await gateway.close()

    async def test_hung_discovery_times_out_and_reaps_the_process(self):
        with tempfile.TemporaryDirectory() as d:
            pidfile = os.path.join(d, "pid")
            session = LocalSession(
                "x", d, quiet=True,
                mcp_servers=[server_spec("slow", "--mode", "hang-on-init", "--pidfile", pidfile)])
            gateway = serve.MCPGateway(session)
            with mock.patch.object(serve, "MCP_CONNECT_SEC", 0.3):
                prompt = await asyncio.wait_for(gateway.connect(), timeout=5)
            self.assertEqual(prompt, "")
            self.assertEqual(gateway.by_name, {})
            self.assertTrue(any("timed out" in line for line in d_logs(session)))
            self.assertTrue(await wait_gone(read_pid(pidfile)))

    async def test_hung_tool_call_is_bounded_by_task_time_and_reaps(self):
        with tempfile.TemporaryDirectory() as d:
            pidfile = os.path.join(d, "pid")
            session = LocalSession(
                "x", d, quiet=True,
                mcp_servers=[server_spec("slow", "--mode", "hang-on-call", "--pidfile", pidfile)])
            gateway = serve.MCPGateway(session)
            try:
                await gateway.connect()
                session.time_left = lambda: 0.2
                result = await asyncio.wait_for(
                    gateway.invoke("slow__lookup", {"query": "beam"}), timeout=5)
                self.assertIn("timed out", result)
                self.assertTrue(await wait_gone(read_pid(pidfile)))
            finally:
                await gateway.close()

    async def test_solve_reaps_stdio_servers_when_it_returns(self):
        class Message:
            def __init__(self, content):
                self.content, self.tool_calls = content, None

            def model_dump(self, exclude_none=True):
                return {"role": "assistant", "content": self.content}

        async def create(**kwargs):
            return SimpleNamespace(
                usage=None,
                choices=[SimpleNamespace(message=Message("done"), finish_reason="stop")],
            )

        with tempfile.TemporaryDirectory() as d:
            pidfile = os.path.join(d, "pid")
            session = LocalSession(
                "Write output/report.md.", d, timeout_sec=60, quiet=True,
                mcp_servers=[server_spec("fixture", "--pidfile", pidfile)])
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
            self.assertEqual(result, "done")
            self.assertTrue(await wait_gone(read_pid(pidfile)))


def d_logs(session):
    return [text for kind, text in session.events if kind == "log"]


class RunLocalMCPSpecTests(unittest.TestCase):

    def test_parse_name_command_args(self):
        spec = run_local.parse_mcp_server('rul=/opt/bin/rul-mcp-wasm --stdio "--pack" "my pack.json"')
        self.assertEqual(spec, {"name": "rul", "command": "/opt/bin/rul-mcp-wasm",
                               "args": ["--stdio", "--pack", "my pack.json"]})
        with self.assertRaises(ValueError):
            run_local.parse_mcp_server("no-equals")

    def test_env_json_specs(self):
        raw = json.dumps([{"name": "a", "command": "x", "args": ["--y"]}])
        self.assertEqual(run_local.mcp_servers_from_env(raw)[0]["command"], "x")
        with self.assertRaises(ValueError):
            run_local.mcp_servers_from_env('{"name": "not-a-list"}')

    def test_local_session_keeps_only_dict_specs(self):
        with tempfile.TemporaryDirectory() as d:
            session = LocalSession("x", d, quiet=True, mcp_servers=[{"name": "a", "command": "x"}, "nope"])
            self.assertEqual(session.mcp_servers, [{"name": "a", "command": "x"}])


if __name__ == "__main__":
    unittest.main()
