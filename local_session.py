# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""A container-free stand-in for taskbridge.Session.

The competition harness talks to a Docker task container through
taskbridge.Session (exec / read_file / write_file over a WebSocket). Colab cannot
run Docker, so this class offers the same small surface backed by a plain
temporary folder on the local machine. serve.solve(session) runs unchanged.

There is NO isolation: the agent's bash commands run as you, on this machine.
Use it on a disposable VM (Colab) or inside your own sandbox.
"""
import asyncio
import os
import time

MAX_OUTPUT = 100_000


class LocalSession:
  """Same attributes and coroutines serve.solve() uses on taskbridge.Session."""

  def __init__(self, instruction, workdir, timeout_sec=1200, quiet=False,
               mcp_servers=None):
    self.instruction = instruction
    self.workdir = os.path.abspath(workdir)
    self.limits = {"agent_timeout_sec": timeout_sec}
    self.mcp_servers = [s for s in (mcp_servers or []) if isinstance(s, dict)]
    self.deadline = time.monotonic() + timeout_sec if timeout_sec else None
    self.final_message = ""
    self.quiet = quiet
    self.tokens = {"input": 0, "output": 0, "cached": 0, "calls": 0}
    self.events = []  # (kind, text) in order, for the transcript

  def time_left(self):
    return None if self.deadline is None else self.deadline - time.monotonic()

  def _path(self, path):
    return path if os.path.isabs(path) else os.path.join(self.workdir, path)

  async def exec(self, command, timeout_sec=120):
    self.events.append(("exec", command))
    proc = await asyncio.create_subprocess_exec(
        "bash", "-c", command, cwd=self.workdir,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    timed_out = False
    try:
      out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    except asyncio.TimeoutError:
      timed_out = True
      proc.kill()
      out, _ = await proc.communicate()
    text = out.decode("utf-8", "replace")
    truncated = len(text) > MAX_OUTPUT
    return {
        "ok": True,
        "exit_code": -1 if timed_out else proc.returncode,
        "output": text[:MAX_OUTPUT],
        "truncated": truncated,
        "timed_out": timed_out,
    }

  async def read_file(self, path):
    self.events.append(("read", path))
    import taskbridge
    try:
      with open(self._path(path), "rb") as fh:
        return fh.read()
    except OSError as exc:
      raise taskbridge.TaskError(f"{type(exc).__name__}: {exc}") from exc

  async def write_file(self, path, data, append=False):
    self.events.append(("write", path))
    import taskbridge
    full = self._path(path)
    if isinstance(data, str):
      data = data.encode("utf-8")
    try:
      os.makedirs(os.path.dirname(full), exist_ok=True)
      with open(full, "ab" if append else "wb") as fh:
        fh.write(data)
      return os.path.getsize(full)
    except OSError as exc:
      raise taskbridge.TaskError(f"{type(exc).__name__}: {exc}") from exc

  async def log(self, text):
    self.events.append(("log", text))
    if not self.quiet:
      print(f"[harness] {text[:300]}", flush=True)

  async def usage(self, model, input_tokens=0, output_tokens=0, cache_read_tokens=0):
    self.tokens["calls"] += 1
    self.tokens["input"] += input_tokens or 0
    self.tokens["output"] += output_tokens or 0
    self.tokens["cached"] += cache_read_tokens or 0
