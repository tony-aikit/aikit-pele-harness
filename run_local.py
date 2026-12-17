#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Run the AI Kit harness (serve.solve) on a task folder WITHOUT Docker.

  export GEMINI_API_KEY=...            # your own key (Colab: Secrets -> userdata)
  python run_local.py --task tasks/beam-mini

It copies the task's data/ into a fresh temp folder, gives the agent the same
three tools the competition harness uses (bash, read_file, write_file), runs the
unchanged agent loop and verification layer, then grades the result with the
task's own grader.py. Nothing is sent anywhere except your model endpoint.
"""
import argparse
import asyncio
import importlib.util
import json
import os
import shlex
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

GEMINI_OPENAI = "https://generativelanguage.googleapis.com/v1beta/openai"


def parse_mcp_server(text):
  """Parses NAME=COMMAND [ARGS...] into a stdio MCP server spec (argv safe)."""
  name, sep, command = text.partition("=")
  if not sep or not name.strip():
    raise ValueError(f"expected NAME=COMMAND [ARGS...], got {text!r}")
  parts = shlex.split(command)
  if not parts:
    raise ValueError(f"no command after '=' in {text!r}")
  return {"name": name.strip(), "command": parts[0], "args": parts[1:]}


def mcp_servers_from_env(raw):
  """Reads PELE_MCP_SERVERS: a JSON list of MCP server spec objects."""
  if not raw or not raw.strip():
    return []
  data = json.loads(raw)
  if not isinstance(data, list) or not all(isinstance(s, dict) for s in data):
    raise ValueError("PELE_MCP_SERVERS must be a JSON list of server specs")
  return data


def main():
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  ap.add_argument("--task", default=os.path.join(HERE, "tasks", "beam-mini"))
  ap.add_argument("--model", default=os.environ.get("MODEL_NAME", "gemini-3.5-flash-lite"))
  ap.add_argument("--base-url", default=os.environ.get("OPENAI_BASE_URL", GEMINI_OPENAI))
  ap.add_argument("--max-calls", type=int, default=25, help="model-call budget (default 25)")
  ap.add_argument("--no-verify", action="store_true", help="turn the verification layer off (baseline arm)")
  ap.add_argument("--timeout-min", type=float, default=20)
  ap.add_argument("--min-interval", default="4.5", help="seconds between model calls (free-tier pacing)")
  ap.add_argument("--keep", action="store_true", help="keep the temp workdir and print its path")
  ap.add_argument("--workdir", help="use this folder instead of a temp one (must not exist)")
  ap.add_argument("--out", help="also write the RESULT JSON to this path")
  ap.add_argument(
      "--mcp-server", action="append", default=[], metavar="NAME=COMMAND [ARGS...]",
      help="attach an extra stdio MCP server for public-data runs (repeatable); "
           "competition sessions never use this flag")
  args = ap.parse_args()

  try:
    mcp_servers = mcp_servers_from_env(os.environ.get("PELE_MCP_SERVERS"))
    mcp_servers += [parse_mcp_server(spec) for spec in args.mcp_server]
  except ValueError as exc:
    ap.error(str(exc))

  key = os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY")
  if not key:
    sys.exit("Set GEMINI_API_KEY (your own key; it is never written to disk by this script).")

  # serve.py reads its settings from the environment at import time.
  os.environ.update({
      "MODEL_NAME": args.model,
      "OPENAI_BASE_URL": args.base_url,
      "OPENAI_API_KEY": key,
      "VERIFY": "0" if args.no_verify else "1",
      "MAX_CALLS": str(args.max_calls),
      "VERIFY_EXTRA": os.environ.get("VERIFY_EXTRA", "6"),
      "REASONING_EFFORT": os.environ.get("REASONING_EFFORT", "medium"),
      "MIN_INTERVAL": str(args.min_interval),
  })
  import serve  # noqa: E402  (after the environment is set)
  from local_session import LocalSession  # noqa: E402

  task = os.path.abspath(args.task)
  workdir = args.workdir or tempfile.mkdtemp(prefix="pele-local-")
  if args.workdir:
    os.makedirs(workdir)
  if os.path.isdir(os.path.join(task, "data")):
    shutil.copytree(os.path.join(task, "data"), os.path.join(workdir, "data"), dirs_exist_ok=True)
  instruction = open(os.path.join(task, "instruction.md")).read().replace("{workdir}", workdir)

  session = LocalSession(
      instruction, workdir, timeout_sec=int(args.timeout_min * 60),
      mcp_servers=mcp_servers)
  print(f"task={task}\nworkdir={workdir}\nmodel={args.model} verify={not args.no_verify} max_calls={args.max_calls}", flush=True)
  if mcp_servers:
    print("mcp_servers=" + ",".join(str(s.get("name", "mcp")) for s in mcp_servers), flush=True)
  error = None
  try:
    asyncio.run(serve.solve(session))
  except Exception as exc:  # report, then still grade what is on disk
    error = f"{type(exc).__name__}: {str(exc)[:300]}"
    print("agent loop stopped:", error, flush=True)

  result = {"model": args.model, "verify": not args.no_verify, "tokens": session.tokens,
            "final_message": (session.final_message or "")[:1500], "error": error}
  grader = os.path.join(task, "grader.py")
  if os.path.isfile(grader):
    spec = importlib.util.spec_from_file_location("task_grader", grader)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    result["grade"] = mod.grade(workdir)
  print("\n=== RESULT ===")
  print(json.dumps(result, indent=2))
  if args.out:
    out_path = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as fh:
      json.dump(result, fh, indent=2)
    print("result written to", out_path, file=sys.stderr)
  if args.keep or args.workdir:
    print("workdir kept at", workdir)
  else:
    shutil.rmtree(workdir, ignore_errors=True)
  return 0 if error is None else 1


if __name__ == "__main__":
  sys.exit(main())
