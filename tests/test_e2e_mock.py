# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""End-to-end test of run_local.py -> serve.solve -> LocalSession -> verify -> grader,
against a scripted fake OpenAI-compatible server. Needs no API key and no network."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tasks", "beam-mini"))
import grader  # noqa: E402


def tool_call(name, args, n):
  return {"role": "assistant", "content": None, "tool_calls": [{
      "id": f"call_{n}", "type": "function",
      "function": {"name": name, "arguments": json.dumps(args)}}]}


class FakeModel:
  """Replays a script of assistant messages and records each request."""

  def __init__(self, script):
    self.script, self.requests = script, []

  def next(self, body):
    self.requests.append(body)
    step = self.script[min(len(self.requests) - 1, len(self.script) - 1)]
    return step(body) if callable(step) else step


def serve(model):
  class H(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
      body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
      msg = model.next(body)
      out = {"id": "x", "object": "chat.completion", "created": 0, "model": body.get("model", "m"),
             "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if msg.get("tool_calls") else "stop"}],
             "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}}
      data = json.dumps(out).encode()
      self.send_response(200)
      self.send_header("Content-Type", "application/json")
      self.send_header("Content-Length", str(len(data)))
      self.end_headers()
      self.wfile.write(data)

    def log_message(self, *a):
      pass

  srv = HTTPServer(("127.0.0.1", 0), H)
  threading.Thread(target=srv.serve_forever, daemon=True).start()
  return srv


def run(model, extra=()):
  srv = serve(model)
  try:
    with tempfile.TemporaryDirectory() as d:
      env = {**os.environ, "GEMINI_API_KEY": "not-a-real-key"}
      p = subprocess.run(
          [sys.executable, os.path.join(ROOT, "run_local.py"), "--task", os.path.join(ROOT, "tasks", "beam-mini"),
           "--base-url", f"http://127.0.0.1:{srv.server_port}/v1", "--min-interval", "0",
           "--max-calls", "10", "--workdir", os.path.join(d, "w"), *extra],
          capture_output=True, text=True, env=env, timeout=120)
  finally:
    srv.shutdown()
  assert "=== RESULT ===" in p.stdout, p.stdout[-1500:] + p.stderr[-1500:]
  return json.loads(p.stdout.split("=== RESULT ===", 1)[1].split("workdir kept", 1)[0]), p


def good_files():
  ref = grader.reference()
  return json.dumps(ref), "# Beam check\n" + "Method and results. " * 30


class MockEndToEnd(unittest.TestCase):

  def test_scripted_model_scores_one_without_any_key(self):
    results, report = good_files()
    m = FakeModel([
        tool_call("write_file", {"path": "output/results.json", "content": results}, 1),
        tool_call("write_file", {"path": "output/report.md", "content": report}, 2),
        {"role": "assistant", "content": "Done: results.json and report.md written."},
    ])
    out, _ = run(m)
    self.assertEqual(out["grade"]["score"], 1.0, out)
    self.assertEqual(len(m.requests), 3)
    self.assertEqual(out["tokens"]["calls"], 3)

  def test_verification_layer_sends_the_agent_back_when_nothing_is_on_disk(self):
    results, report = good_files()
    m = FakeModel([
        {"role": "assistant", "content": "All done, trust me."},  # nothing written
        tool_call("write_file", {"path": "output/results.json", "content": results}, 1),
        tool_call("write_file", {"path": "output/report.md", "content": report}, 2),
        {"role": "assistant", "content": "Now really done."},
    ])
    out, _ = run(m)
    self.assertEqual(out["grade"]["score"], 1.0, out)
    second = m.requests[1]["messages"][-1]
    self.assertEqual(second["role"], "user")
    self.assertIn("Result check before finishing", second["content"])

  def test_without_verification_the_same_agent_stops_with_nothing(self):
    m = FakeModel([{"role": "assistant", "content": "All done, trust me."}])
    out, _ = run(m, ("--no-verify",))
    self.assertEqual(out["grade"]["score"], 0.0)
    self.assertEqual(len(m.requests), 1)


if __name__ == "__main__":
  unittest.main()
