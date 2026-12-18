# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Offline tests for the zero-tunnel ephemeral Colab batch runner."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import colab_batch  # noqa: E402


class ColabBatchTests(unittest.TestCase):

    def test_parse_arms_and_trial_plan(self):
        self.assertEqual(colab_batch.parse_arms("b0,v1,b0"), ["b0", "v1"])
        self.assertEqual(colab_batch.parse_arms(["v1"]), ["v1"])
        with self.assertRaises(ValueError):
            colab_batch.parse_arms("nope")
        self.assertEqual(colab_batch.trial_plan(["b0", "v1"], 2), [
            {"arm": "b0", "repeat": 1}, {"arm": "v1", "repeat": 1},
            {"arm": "b0", "repeat": 2}, {"arm": "v1", "repeat": 2},
        ])
        with self.assertRaises(ValueError):
            colab_batch.trial_plan(["b0"], 0)

    def test_default_model_is_gemini_helium_and_cost_proxy_uses_its_rates(self):
        self.assertEqual(colab_batch.DEFAULT_MODEL, "gemini-helium")
        self.assertEqual(
            colab_batch.cost_proxy({"input": 1_000_000, "cached": 0, "output": 1_000_000}),
            9.0)
        self.assertEqual(
            colab_batch.cost_proxy({"input": 1_000_000, "cached": 1_000_000, "output": 0}),
            0.075)

    def test_summarize_mean_delta_errors_and_cost_proxy(self):
        rows = [
            {"arm": "b0", "score": 0.2, "tokens": {"input": 1000, "cached": 0, "output": 100, "calls": 2}, "wall_s": 10.0},
            {"arm": "b0", "score": 0.4, "tokens": {"input": 1000, "cached": 1000, "output": 100, "calls": 2}, "wall_s": 20.0},
            {"arm": "v1", "score": 0.5, "tokens": {"input": 1000, "cached": 0, "output": 100, "calls": 3}, "wall_s": 5.5, "error": "smoke"},
        ]
        for row in rows:
            row["cost_proxy_usd"] = colab_batch.cost_proxy(row["tokens"])
        summary = colab_batch.summarize(rows)
        b0, v1 = summary["per_arm"]["b0"], summary["per_arm"]["v1"]
        self.assertEqual((b0["n"], b0["n_scored"], b0["mean_score"]), (2, 2, 0.3))
        self.assertEqual(b0["total_tokens"]["calls"], 4)
        self.assertEqual(b0["errors"], 0)
        self.assertEqual(v1["errors"], 1)
        self.assertEqual(summary["delta_v1_minus_b0"], 0.2)
        self.assertIn("not money spent", summary["cost_proxy_note"])

    def test_plan_command_lists_every_trial(self):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(buf):
            rc = colab_batch.main(["plan", "--arms", "b0,v1", "--repeats", "2"])
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertEqual(out.count("trial "), 4)
        self.assertIn("arm=b0 repeat=2", out)
        self.assertIn("arm=v1 repeat=1", out)
        self.assertIn("model=gemini-helium", out)

    def test_run_with_a_local_fake_model_writes_the_grid(self):
        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                out = {"id": "x", "object": "chat.completion", "created": 0,
                       "model": body.get("model", "m"),
                       "choices": [{"index": 0, "message": {"role": "assistant", "content": "Done."},
                                     "finish_reason": "stop"}],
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
        try:
            with tempfile.TemporaryDirectory() as d, mock.patch.dict(
                    os.environ, {"GEMINI_API_KEY": "not-a-real-key"}):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = colab_batch.main([
                        "run", "--arms", "b0,v1", "--repeats", "1",
                        "--out-dir", d, "--max-calls", "2", "--min-interval", "0",
                        "--timeout-min", "5", "--base-url",
                        f"http://127.0.0.1:{srv.server_port}/v1", "--model", "gemini-helium",
                    ])
                self.assertEqual(rc, 0, buf.getvalue()[-2000:])
                with open(os.path.join(d, "colab-grid.json")) as fh:
                    grid = json.load(fh)
                self.assertEqual([row["arm"] for row in grid["rows"]], ["b0", "v1"])
                self.assertEqual([row["verify"] for row in grid["rows"]], [False, True])
                self.assertTrue(all(row["error"] is None for row in grid["rows"]))
                self.assertIsInstance(grid["rows"][0]["score"], float)
                self.assertEqual(grid["summary"]["per_arm"]["b0"]["n"], 1)
                self.assertEqual(grid["summary"]["per_arm"]["v1"]["n"], 1)
                self.assertIn("delta_v1_minus_b0", grid["summary"])
                self.assertTrue(all(row.get("cost_proxy_usd") is not None for row in grid["rows"]))
                self.assertEqual(len(os.listdir(d)), 5)  # 2 results, 2 logs, 1 grid
        finally:
            srv.shutdown()
            srv.server_close()

    def test_remote_dry_run_needs_no_key_and_prints_the_plan(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {}, clear=True):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = colab_batch.main([
                    "remote", "--dry-run", "--arms", "b0,v1", "--repeats", "2",
                    "--out", os.path.join(d, "grid.json"), "--session", "pele-test",
                ])
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("DRY RUN", out)
        self.assertIn("session=pele-test", out)
        self.assertIn("trial 4/4", out)
        self.assertIn("colab stop", out)
        self.assertFalse(os.path.exists(d))

    def test_generated_bootstrap_compiles_and_uses_the_vm_python(self):
        src = colab_batch._bootstrap_sources(["run", "--arms", "b0,v1"])
        compile(src, "<bootstrap>", "exec")
        self.assertNotIn(sys.executable, src)
        self.assertIn("sys.executable, \"tools/colab_batch.py\"", src)

    def test_remote_failure_still_stops_its_session(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(list(cmd))
            if cmd[0] == "git" and "archive" in cmd:
                out = cmd[cmd.index("-o") + 1]
                Path(out).write_bytes(b"archive")
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd[0] == "git":
                return subprocess.CompletedProcess(cmd, 0, "deadbeef\n", "")
            if "exec" in cmd:
                return subprocess.CompletedProcess(cmd, 1, "", "exec failed")
            if "download" in cmd:
                return subprocess.CompletedProcess(cmd, 1, "", "download failed")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with tempfile.TemporaryDirectory() as d, mock.patch.dict(
                os.environ, {"GEMINI_API_KEY": "not-a-real-key"}), mock.patch.object(
                    colab_batch.subprocess, "run", side_effect=fake_run):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                rc = colab_batch.main([
                    "remote", "--out", os.path.join(d, "grid.json"), "--session", "pele-test",
                    "--colab", "/fake/colab", "--repeats", "1", "--arms", "v1",
                ])
        self.assertEqual(rc, 1)
        colab_calls = [c for c in calls if c[0] == "/fake/colab"]
        self.assertEqual([c[2] for c in colab_calls], ["new", "upload", "exec", "download", "stop"])
        self.assertIn("pele-test", colab_calls[-1])
        self.assertNotIn("GEMINI_API_KEY=not-a-real-key", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
