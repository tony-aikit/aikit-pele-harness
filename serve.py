# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""An AI Kit harness: one model, container tools, task MCP tools, one loop.

The model gets the task and tools that act in the task container. Besides the
built-in bash/read_file/write_file tools, a task can offer its own applications
through local MCP servers. Those tools are discovered per task and exposed to
the model directly when the catalog is small, or through mcp_find/mcp_call
when it is large. Each tool call runs in the task and its result goes back to
the model, until the model answers without calling a tool. That answer is the
final message.
"""

import asyncio
import json
import os
import re

import openai
import taskbridge
import time
import verify

MODEL = os.environ["MODEL_NAME"]
# The model's highest reasoning level: max for Claude, GLM, GPT-6 and
# DeepSeek-V4, high for the others (Gemini refuses max). REASONING_EFFORT
# overrides it.
MAX_EFFORT_MODELS = ("claude", "glm", "gpt-6", "deepseek-v4")
EFFORT = os.environ.get("REASONING_EFFORT") or (
    "max" if any(m in MODEL.lower() for m in MAX_EFFORT_MODELS) else "high"
)
WRAP_UP_SEC = 240  # ask for the summary this long before the time limit
WRAP_UP = {
    "role": "user",
    "content": "Time is almost up. Stop and reply with your summary.",
}
RESULT_CHARS = 20_000  # a longer tool result loses its middle
# Seconds between retries once the SDK's own quick retries are exhausted.
RETRY_WAITS = (5, 15, 30, 60, 90, 120, 120, 180, 180, 240, 240, 300)
# How endpoints word a 400 saying the conversation no longer fits the context
# window: Claude, OpenAI and vLLM, Gemini, xAI.
CONTEXT_FULL = re.compile(
    r"context.?(length|window)|prompt is too long|maximum prompt length"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
CUT_KEEP = 1000  # characters a tool result keeps once the context is full
# times in a row an empty or cut-off reply gets a "continue" before the run
# stops
MAX_NUDGES = 3
# lower it for a small context window
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
# Claude caches a prompt prefix only when marked with cache_control. Each call
# marks the system prompt and the latest message (using 2 of Claude's 4 cache
# breakpoints) so each turn reads the prior conversation from cache. Other
# providers cache automatically without markers.
CACHE_MARK = "claude" in MODEL.lower()
# --- AI Kit additions (MIT): call budget, free-tier pacing, verification layer
VERIFY = os.environ.get("VERIFY", "0") == "1"
MAX_CALLS = int(os.environ.get("MAX_CALLS", "45"))        # same for both arms
VERIFY_EXTRA = int(os.environ.get("VERIFY_EXTRA", "10"))  # extra calls only the verifier may spend
VERIFY_ROUNDS = 3
MIN_INTERVAL = float(os.environ.get("MIN_INTERVAL", "4.5"))
TPM_LIMIT = int(os.environ.get("TPM_LIMIT", "230000"))
_sent = []  # (time, prompt_tokens)


async def pace(est_tokens):
  """Keeps calls under the endpoint's requests- and tokens-per-minute limits."""
  while True:
    now = time.time()
    while _sent and now - _sent[0][0] > 60:
      _sent.pop(0)
    last = _sent[-1][0] if _sent else 0
    used = sum(t for _, t in _sent)
    # A single prompt can be larger than TPM_LIMIT. Waiting for that budget
    # can never succeed (used stays 0 without a request), so allow the call
    # once there is no recent request in the window.
    if now - last >= MIN_INTERVAL and (
        not _sent or used + est_tokens <= TPM_LIMIT
    ):
      return
    await asyncio.sleep(1.0)

# The evaluator sets OPENAI_BASE_URL and OPENAI_API_KEY for every model.
# The SDK handles quick retries; recover() handles longer backoffs. Because
# calls are non-streaming, a max-effort response can take over 15 minutes
# before any bytes arrive, so the timeout matches the egress proxy's 30-minute
# idle limit.
client = openai.AsyncOpenAI(max_retries=5, timeout=1800)

SYSTEM = """You are an expert engineer working on a task in a Linux container with no internet access. Your tools \
act inside it, and bash starts in {workdir}. Read the task and the files it points to before you start. Compute with \
code, not by hand. Write each deliverable exactly where and in the format the task asks, then open it again to check \
it. When you are done, reply without calling a tool: a short summary of each deliverable, where it is, and the key \
results.{mcp}"""


def tool(name, description, required=None, **params):
  """Builds an OpenAI function-tool definition dictionary.

  Args:
    name: Tool function name.
    description: Human-readable tool description.
    required: Parameter names the model must provide; defaults to all.
    **params: Parameter names mapped to JSON Schema type strings or schemas.

  Returns:
    An OpenAI function-tool specification dictionary.
  """
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": {
                  k: (v if isinstance(v, dict) else {"type": v})
                  for k, v in params.items()
              },
              "required": list(params) if required is None else required,
          },
      },
  }


def bool_arg(args, name, default=False):
  """Reads a boolean tool argument, accepting only booleans or true/false."""
  value = args.get(name, default)
  if isinstance(value, bool):
    return value
  if isinstance(value, str):
    lowered = value.strip().lower()
    if lowered in ("true", "1"):
      return True
    if lowered in ("false", "0"):
      return False
  raise ValueError(f"{name} must be true or false")


TOOLS = [
    tool(
        "bash",
        "Run a bash command in the task container and return its exit code and"
        " output. timeout_sec defaults to 120 and is capped at 600.",
        required=["command"],
        command="string",
        timeout_sec={
            "type": "integer",
            "description": (
                "Stop the command after this many seconds (default 120, max 600)."
            ),
            "minimum": 1,
            "maximum": 600,
        },
    ),
    tool(
        "read_file",
        "Read a text file from the task container.",
        required=["path"],
        path="string",
    ),
    tool(
        "write_file",
        "Create or overwrite a file; parent folders are created. Use"
        " append=true to add a large file in parts.",
        required=["path", "content"],
        path="string",
        content="string",
        append={
            "type": "boolean",
            "description": "Add to the end of the file instead of overwriting.",
        },
    ),
    tool(
        "edit_file",
        "Replace exact text in a file. old_text must occur exactly once unless"
        " replace_all is true.",
        required=["path", "old_text", "new_text"],
        path="string",
        old_text="string",
        new_text="string",
        replace_all={"type": "boolean"},
    ),
]

# MCP tools are offered directly up to this many characters of function JSON in
# one request and at most MAX_TOOLS functions in total (a provider limit).
DIRECT_MCP_CHARS = int(os.environ.get("DIRECT_MCP_CHARS", "40000"))
MCP_CONNECT_SEC = float(os.environ.get("MCP_CONNECT_SEC", "120"))
MAX_TOOLS = 128

MCP_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "mcp_find",
            "description": (
                "Show the description and parameters of the task's own tools"
                " that match a query."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "A tool name, or words describing what you need."
                        ),
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mcp_call",
            "description": "Run one of the task's own tools.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tool": {
                        "type": "string",
                        "description": "The tool's name as listed.",
                    },
                    "arguments": {
                        "type": "object",
                        "description": "The tool's JSON arguments (default {}).",
                    },
                },
                "required": ["tool"],
            },
        },
    },
]

MCP_DIRECT = (
    "\n\nThe task also offers its own tools, exposed as the functions named"
    " <server>__<tool>. They use the task's documents, spreadsheets, email,"
    " CAD and other local applications."
)
MCP_CATALOG = (
    "\n\nThe task also offers its own tools, listed below by server. Call"
    " mcp_find to see a tool's parameters, then mcp_call to run it.\n"
    "{catalog}"
)


def unique_name(name, taken):
  """Returns `name` cut to 64 chars, with _2, _3, ... appended if taken."""
  candidate, n = name[:64], 1
  while candidate in taken:
    n += 1
    candidate = f"{name[:63 - len(str(n))]}_{n}"
  return candidate


class MCPServer(taskbridge.MCPClient):
  """A task MCP server: handshake, tool discovery, and result formatting."""

  def __init__(self, session, spec):
    super().__init__(session, str(spec["url"]), client="aikit-harness")
    self.name = str(spec.get("name") or "mcp")
    self.tools = []

  async def start(self):
    """Initializes the MCP session and fetches the server's tool list."""
    await self.initialize()
    self.tools = await self.list_tools()

  async def call(self, name, arguments):
    """Calls tool `name` and returns its content as text.

    Text blocks are joined; resources and links are included as compact JSON;
    binary content is described rather than embedded in the conversation.
    """
    result = await self.call_tool(name, arguments)
    parts = []
    content = (
        result.get("content") if isinstance(result.get("content"), list) else []
    )
    for item in content:
      kind = item.get("type") if isinstance(item, dict) else None
      if kind == "text":
        parts.append(str(item.get("text", "")))
      elif kind == "resource":
        parts.append(json.dumps(item.get("resource"))[:RESULT_CHARS])
      elif kind == "resource_link":
        parts.append(json.dumps(item)[:RESULT_CHARS])
      else:
        parts.append(f"[{kind or 'unknown'} content not shown]")
    if not parts and result.get("structuredContent") is not None:
      parts.append(json.dumps(result["structuredContent"]))
    text = "\n".join(parts) or "(no content)"
    return f"error: {text}" if result.get("isError") else text


class StdioMCPServer(taskbridge.MCPClient):
  """A task MCP server spoken to over a child process's stdin/stdout."""

  def __init__(self, session, spec):
    super().__init__(session, "", client="aikit-harness")
    self.name = str(spec.get("name") or "mcp")
    self.command = str(spec.get("command") or "")
    if not self.command:
      raise ValueError("stdio MCP spec needs a command")
    args = spec.get("args") or []
    if not isinstance(args, (list, tuple)):
      raise ValueError("stdio MCP spec args must be a list")
    self.args = [str(arg) for arg in args]
    self.env = None
    if isinstance(spec.get("env"), dict):
      self.env = {
          **os.environ,
          **{str(k): str(v) for k, v in spec["env"].items()},
      }
    self.cwd = spec.get("cwd") or getattr(session, "workdir", None) or None
    self.tools = []
    self.proc = None
    self._ids = 0
    self._lock = asyncio.Lock()
    self._stderr_tail = ""
    self._stderr_task = None
    self._closed = False

  async def start(self):
    """Spawns the server and runs the MCP handshake and tool discovery."""
    try:
      self.proc = await asyncio.create_subprocess_exec(
          self.command, *self.args,
          stdin=asyncio.subprocess.PIPE,
          stdout=asyncio.subprocess.PIPE,
          stderr=asyncio.subprocess.PIPE,
          cwd=self.cwd,
          env=self.env,
          limit=4 * 1024 * 1024,
      )
    except (OSError, ValueError) as exc:
      raise taskbridge.MCPError(
          f"cannot start {self.command}: {exc}") from exc
    self._stderr_task = asyncio.create_task(self._drain_stderr())
    try:
      await self.initialize()
      self.tools = await self.list_tools()
    except BaseException:
      await self.close()
      raise

  async def call(self, name, arguments):
    """Calls tool `name` and returns its content as text (same shape as MCPServer)."""
    result = await self.call_tool(name, arguments)
    parts = []
    content = (
        result.get("content") if isinstance(result.get("content"), list) else []
    )
    for item in content:
      kind = item.get("type") if isinstance(item, dict) else None
      if kind == "text":
        parts.append(str(item.get("text", "")))
      elif kind == "resource":
        parts.append(json.dumps(item.get("resource"))[:RESULT_CHARS])
      elif kind == "resource_link":
        parts.append(json.dumps(item)[:RESULT_CHARS])
      else:
        parts.append(f"[{kind or 'unknown'} content not shown]")
    if not parts and result.get("structuredContent") is not None:
      parts.append(json.dumps(result["structuredContent"]))
    text = "\n".join(parts) or "(no content)"
    return f"error: {text}" if result.get("isError") else text

  async def _drain_stderr(self):
    """Keeps a short stderr tail so a failed server can explain itself."""
    try:
      assert self.proc is not None and self.proc.stderr is not None
      while True:
        chunk = await self.proc.stderr.read(4096)
        if not chunk:
          break
        self._stderr_tail = (
            self._stderr_tail + chunk.decode("utf-8", "replace"))[-2000:]
    except asyncio.CancelledError:
      raise
    except Exception:
      pass

  async def _write(self, message):
    if self.proc is None or self.proc.stdin is None:
      raise taskbridge.MCPError(f"stdio server {self.name} is not running")
    try:
      self.proc.stdin.write((json.dumps(message) + "\n").encode())
      await self.proc.stdin.drain()
    except (OSError, ConnectionError) as exc:
      raise taskbridge.MCPError(
          f"stdio server {self.name} closed its input: {exc}") from exc

  async def _read_reply(self, method, want_id):
    assert self.proc is not None and self.proc.stdout is not None
    while True:
      line = await self.proc.stdout.readline()
      if not line:
        await asyncio.sleep(0)
        tail = self._stderr_tail.strip()[-300:]
        await self.close()
        detail = f": {tail}" if tail else ""
        raise taskbridge.MCPError(
            f"{method}: stdio server {self.name} closed its output{detail}")
      text = line.decode("utf-8", "replace").strip()
      if not text:
        continue
      try:
        message = json.loads(text)
      except ValueError:
        continue  # tolerate stray non-protocol output on stdout
      if not isinstance(message, dict):
        continue
      if "method" in message and "id" in message:
        # A server-to-client request (e.g. ping): answer so it never waits.
        await self._write({
            "jsonrpc": "2.0", "id": message["id"],
            "error": {"code": -32601, "message": "method not supported"},
        })
        continue
      if message.get("id") != want_id:
        continue  # notification, or a response to an earlier timed-out call
      if "error" in message:
        raise taskbridge.MCPError(f"{method}: {message['error']}")
      result = message.get("result")
      return result if isinstance(result, dict) else {}

  async def rpc(self, method, params=None, notify=False):
    """Sends one newline-delimited JSON-RPC message and reads its reply."""
    if self._closed or self.proc is None:
      raise taskbridge.MCPError(f"{method}: stdio server {self.name} is not running")
    message = {
        "jsonrpc": "2.0",
        "method": method,
        **({"params": params} if params is not None else {}),
    }
    if not notify:
      message["id"] = None
    async with self._lock:
      if notify:
        await self._write(message)
        return None
      self._ids += 1
      message["id"] = self._ids
      try:
        await self._write(message)
        return await self._read_reply(method, self._ids)
      except asyncio.CancelledError:
        await self.close()
        raise
      except taskbridge.MCPError as exc:
        if self.proc is None or self.proc.returncode is not None:
          await self.close()
        elif "closed its output" in str(exc):
          await self.close()
        raise

  async def close(self):
    """Stops the child process and waits until it is gone (idempotent)."""
    self._closed = True
    proc, self.proc = self.proc, None
    if proc is not None:
      if proc.stdin is not None:
        try:
          proc.stdin.close()
        except Exception:
          pass
      if proc.returncode is None:
        try:
          proc.terminate()
        except ProcessLookupError:
          pass
        try:
          await asyncio.wait_for(proc.wait(), timeout=1.0)
        except asyncio.TimeoutError:
          try:
            proc.kill()
          except ProcessLookupError:
            pass
          try:
            await asyncio.wait_for(proc.wait(), timeout=2.0)
          except asyncio.TimeoutError:
            pass
    task, self._stderr_task = self._stderr_task, None
    if task is not None and not task.done():
      task.cancel()
      try:
        await task
      except (asyncio.CancelledError, Exception):
        pass


class MCPGateway:
  """The task's MCP servers and the tools they expose for one solve session.

  Small catalogs become direct functions named `<server>__<tool>`. Larger ones
  are kept behind mcp_find/mcp_call so every prompt does not carry hundreds of
  schemas. The gateway works on one session only; no MCP server state is global.
  """

  def __init__(self, session):
    self.session = session
    self.servers = []
    self.by_name = {}
    self.functions = []
    self.direct = False
    self.catalog = ""
    self.mode = "none"

  async def connect(self):
    """Connects to all task MCP servers and returns a system-prompt section."""
    budget = MCP_CONNECT_SEC
    left = self.session.time_left()
    if left is not None:
      budget = min(budget, max(1.0, left - WRAP_UP_SEC))
    deadline = time.monotonic() + budget
    for spec in self.session.mcp_servers:
      if not isinstance(spec, dict):
        continue
      url = spec.get("url")
      command = spec.get("command")
      has_url = isinstance(url, str) and bool(url)
      has_command = isinstance(command, str) and bool(command)
      if not has_url and not has_command:
        continue
      remaining = deadline - time.monotonic()
      if remaining <= 0:
        await self.session.log("MCP tool discovery time budget exhausted")
        break
      server = (MCPServer(self.session, spec) if has_url
                else StdioMCPServer(self.session, spec))
      try:
        await asyncio.wait_for(server.start(), timeout=remaining)
      except asyncio.TimeoutError:
        await self.session.log(
            f"MCP server {server.name} timed out during discovery"
        )
        close = getattr(server, "close", None)
        if close is not None:
          await close()
        continue
      except taskbridge.Cancelled:
        raise
      except Exception as exc:  # a failed app must not abort the whole task
        await self.session.log(
            f"MCP server {server.name} unavailable: {type(exc).__name__}:"
            f" {str(exc)[:200]}"
        )
        close = getattr(server, "close", None)
        if close is not None:
          await close()
        continue
      if not server.tools:
        await self.session.log(f"MCP server {server.name}: 0 tools")
        continue
      self.servers.append(server)
      names = []
      for definition in server.tools:
        original = definition["name"]
        base = re.sub(r"[^A-Za-z0-9_-]", "_", f"{server.name}__{original}")
        if not re.match(r"[A-Za-z_]", base):
          base = "_" + base
        exposed = unique_name(base, self.by_name)
        schema = definition.get("inputSchema")
        schema = dict(schema) if isinstance(schema, dict) else {}
        schema.pop("$schema", None)
        if not schema:
          schema = {"type": "object", "properties": {}}
        elif "type" not in schema:
          schema = {"type": "object", **schema}
        self.by_name[exposed] = (server, definition)
        names.append(exposed)
        self.functions.append({
            "type": "function",
            "function": {
                "name": exposed,
                "description": str(
                    definition.get("description") or original
                )[:1024],
                "parameters": schema,
            },
        })
      self.catalog += f"\n{server.name}: {', '.join(names)}"
      await self.session.log(
          f"MCP server {server.name}: {len(server.tools)} tools"
      )
    if not self.by_name:
      return ""
    if (
        len(json.dumps(self.functions)) <= DIRECT_MCP_CHARS
        and len(TOOLS) + len(self.functions) <= MAX_TOOLS
    ):
      self.direct = True
      self.mode = "direct"
      return MCP_DIRECT
    self.mode = "catalog"
    return self.catalog_prompt()

  def catalog_prompt(self):
    """Returns the catalog-mode prompt for the tools discovered so far."""
    return MCP_CATALOG.format(catalog=self.catalog)

  async def close(self):
    """Reaps every stdio server process this gateway started."""
    servers, self.servers = self.servers, []
    for server in servers:
      close = getattr(server, "close", None)
      if close is None:
        continue
      try:
        await close()
      except Exception:
        pass

  def tool_specs(self):
    """Returns the MCP function definitions to add to this task's tool list."""
    if not self.by_name:
      return []
    return self.functions if self.direct else MCP_TOOLS

  def find(self, query):
    """Returns descriptions and parameter schemas for matching MCP tools."""
    words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if w]

    def score(item):
      name, (_, definition) = item
      text = f"{name} {definition.get('description') or ''}".lower()
      return (
          (query == name) * 100
          + sum(word in name.lower() for word in words) * 3
          + sum(word in text for word in words)
      )

    best = [
        item
        for item in sorted(self.by_name.items(), key=score, reverse=True)[:8]
        if score(item) > 0
    ]
    if not best:
      return (
          f"no tool matches {query!r}; the available tool names are listed in"
          " the system prompt"
      )
    found = []
    for name, (_, definition) in best:
      entry = (
          f"{name}: {str(definition.get('description') or '')[:400]}\n"
          "parameters: "
          + json.dumps(
              definition.get("inputSchema") or {}, separators=(",", ":"))
      )
      if len(entry) > RESULT_CHARS:
        # Do not let the harness's middle-clip put its marker inside the JSON.
        entry = (
            entry[:RESULT_CHARS - 100].rstrip()
            + "\n[... schema truncated; call the tool with a simple object ...]"
        )
      found.append(entry)
    while len(found) > 1 and len("\n\n".join(found)) > RESULT_CHARS:
      found.pop()
    return "\n\n".join(found)[:RESULT_CHARS]

  async def invoke(self, name, args):
    """Runs a direct MCP tool or mcp_find/mcp_call; returns None if not ours."""
    if name in self.by_name:
      server, definition = self.by_name[name]
      return await self._call_server_tool(name, server, definition, args)
    if name == "mcp_find":
      return self.find(str(args.get("query", "")))
    if name == "mcp_call":
      target = args.get("tool")
      if not isinstance(target, str) or target not in self.by_name:
        return f"error: there is no task tool named {target!r}; use mcp_find"
      arguments = args.get("arguments") or {}
      if isinstance(arguments, str):
        try:
          arguments = json.loads(arguments)
        except ValueError as exc:
          return f"error: the tool arguments are not valid JSON ({exc})"
      if not isinstance(arguments, dict):
        return "error: the tool arguments must be a JSON object"
      server, definition = self.by_name[target]
      return await self._call_server_tool(
          target, server, definition, arguments)
    return None

  def call_timeout(self):
    """Leaves room for the final summary before the evaluator deadline."""
    left = self.session.time_left()
    if left is None:
      return None
    if left < WRAP_UP_SEC:
      return max(0.05, left)
    return max(1.0, left - WRAP_UP_SEC)

  async def _call_server_tool(self, name, server, definition, arguments):
    """Calls one MCP tool without losing the task's wrap-up time."""
    try:
      result = server.call(definition["name"], arguments)
      timeout = self.call_timeout()
      if timeout is not None:
        result = await asyncio.wait_for(result, timeout=timeout)
      else:
        result = await result
      return result
    except asyncio.TimeoutError:
      return f"error: MCP tool {name} timed out before the task deadline"
    except taskbridge.Cancelled:
      raise
    except Exception as exc:
      return f"error: MCP tool {name} failed: {type(exc).__name__}: {exc}"


def clip(text):
  """Truncates `text` in the middle if it exceeds `RESULT_CHARS` characters.

  Args:
    text: Tool output string to clip.

  Returns:
    The original string if within `RESULT_CHARS`, or a middle-truncated string.
  """
  if len(text) <= RESULT_CHARS:
    return text
  half = RESULT_CHARS // 2
  return (
      f"{text[:half]}\n[... {len(text) - RESULT_CHARS} characters cut"
      f" ...]\n{text[-half:]}"
  )


def marked(messages):
  """Returns the messages a model call sends.

  For Claude, this is a copy whose system prompt and newest message carry
  `cache_control`. The stored conversation stays as it is, so each turn marks
  its own newest message.

  Args:
    messages: The conversation so far, in OpenAI chat format.

  Returns:
    `messages` itself for other models, or the marked copy for Claude.
  """
  if not CACHE_MARK:
    return messages
  out = list(messages)
  for i in {0, len(out) - 1}:
    m, content = out[i], out[i].get("content")
    if isinstance(content, str) and content:
      out[i] = {
          **m,
          "content": [{
              "type": "text",
              "text": content,
              "cache_control": {"type": "ephemeral"},
          }],
      }
    else:
      out[i] = {**m, "cache_control": {"type": "ephemeral"}}
  return out


async def run_tool(session, fn, gateway=None):
  """Executes a single tool call in the task container and returns its output.

  Rewrites `fn["arguments"]` as canonical JSON (or `"{}"` if invalid) so the
  conversation history remains valid for strict endpoints. Any tool failure is
  returned as an error string for the model.

  Args:
    session: Active `taskbridge.Session` connected to the task container.
    fn: Function-call dictionary containing `name` and `arguments`.
    gateway: Optional `MCPGateway` for this task's own MCP tools.

  Returns:
    The clipped tool output or error string to send back to the model.
  """
  name = fn["name"]
  try:
    args = json.loads(fn["arguments"] or "{}")
    if not isinstance(args, dict):
      raise TypeError("not a JSON object")
    fn["arguments"] = json.dumps(args, allow_nan=False)
  except (TypeError, ValueError) as exc:
    fn["arguments"] = "{}"
    return (
        f"error: the arguments are not a JSON object ({exc}); send the call"
        " again"
    )
  try:
    if gateway is not None:
      handled = await gateway.invoke(name, args)
      if handled is not None:
        return clip(handled)
    if name == "bash":
      timeout = args.get("timeout_sec", 120)
      if timeout is None:
        timeout = 120
      try:
        timeout = int(timeout)
      except (TypeError, ValueError):
        return "error: timeout_sec must be an integer"
      if timeout < 1:
        return "error: timeout_sec must be at least 1"
      timeout = min(timeout, taskbridge.MAX_TIMEOUT_SEC)
      left = session.time_left()
      if left is not None:
        timeout = min(timeout, max(1, int(left - WRAP_UP_SEC)))
      result = await session.exec(args["command"], timeout_sec=timeout)
      timed_out = " (timed out)" if result.get("timed_out") else ""
      return clip(
          f"exit code {result['exit_code']}{timed_out}\n{result['output']}"
      )
    if name == "read_file":
      data = await session.read_file(args["path"])
      if b"\0" in data[:8192]:
        return (
            f"{args['path']} is a binary file ({len(data)} bytes);"
            " inspect it with bash (python3, unzip -l, ...)"
        )
      return clip(data.decode("utf-8", "replace") or "(empty file)")
    if name == "write_file":
      append = bool_arg(args, "append")
      return (
          f"wrote {await session.write_file(args['path'], args['content'], append)}"
          f" bytes to {args['path']}"
      )
    if name == "edit_file":
      path, old_text, new_text = args["path"], args["old_text"], args["new_text"]
      replace_all = bool_arg(args, "replace_all")
      text = (await session.read_file(path)).decode("utf-8")
      count = text.count(old_text) if old_text else 0
      if count == 0:
        return f"error: old_text was not found in {path}"
      if count > 1 and not replace_all:
        return (
            f"error: old_text occurs {count} times in {path}; add context to"
            " make it unique, or set replace_all"
        )
      await session.write_file(
          path,
          text.replace(old_text, new_text, -1 if replace_all else 1),
      )
      return f"replaced {count if replace_all else 1} occurrence(s) in {path}"
    return f"error: there is no tool named {name}"
  # ValueError: content with an unpaired surrogate
  except (taskbridge.TaskError, KeyError, TypeError, ValueError) as exc:
    return f"error: {type(exc).__name__}: {exc}"


async def recover(session, messages, exc, waits, until):
  """Handles a failed model call and returns whether to retry.

  On a 400 context-overflow error, shortens the oldest tool results. On a rate
  limit, server error, or connection drop, sleeps for the next interval in
  `RETRY_WAITS` (capped at the wrap-up deadline). Errors are logged rather than
  added to the conversation.

  Args:
    session: Active `taskbridge.Session` for the task.
    messages: The conversation, shortened in place when the context is full.
    exc: The `openai.APIError` the call raised.
    waits: Iterator over the remaining intervals in `RETRY_WAITS`.
    until: Seconds before the time limit at which the wrap-up starts.

  Returns:
    `True` to retry the call, `False` to re-raise.
  """
  status = getattr(exc, "status_code", None)  # None: no HTTP answer
  if status == 400 and CONTEXT_FULL.search(str(exc)):
    return await shorten(session, messages)
  wait = next(waits, None)
  if wait is None or not (
      status is None or status in (408, 409, 429) or status >= 500
  ):
    return False
  left = session.time_left()
  if left is not None and left > until:
    wait = min(wait, left - until)
  elif left is not None:
    wait = min(wait, max(0.0, left - 1.0))
  if wait <= 0:
    await session.log("not enough time to retry the model call")
    return False
  await session.log(
      f"model call failed ({str(exc)[:200]}); again in {wait:.0f} s"
  )
  await asyncio.sleep(wait)
  return True


async def shorten(session, messages):
  """Truncates the older half of long tool results to `CUT_KEEP` characters.

  Repeated calls truncate progressively newer results. Claude's thinking blocks
  are kept intact because each block's signature is self-contained and Claude
  rejects tool loops if the latest assistant turn loses its thinking block.

  Args:
    session: Active `taskbridge.Session` for the task.
    messages: The conversation, modified in place.

  Returns:
    Whether any tool result was truncated.
  """
  long = [
      n
      for n, m in enumerate(messages)
      if m["role"] == "tool" and len(m["content"]) > 2 * CUT_KEEP
  ]
  if not long:
    return False
  cut = long[: max(1, len(long) // 2)]
  for n in cut:
    messages[n]["content"] = (
        messages[n]["content"][:CUT_KEEP]
        + "\n[... cut to save context; run the tool again if needed]"
    )
  await session.log(f"context full: cut {len(cut)} old tool results")
  return True


async def solve(session):
  """Runs the tool-calling loop on `session` until completion.

  Args:
    session: Active `taskbridge.Session` for the task.

  Returns:
    The final summary message from the model.
  """
  gateway = MCPGateway(session)
  try:
    mcp_prompt = await gateway.connect()
    tools = TOOLS + gateway.tool_specs()
    messages = [
        {"role": "system", "content": SYSTEM.format(
            workdir=session.workdir, mcp=mcp_prompt)},
        {"role": "user", "content": session.instruction},
    ]
    # head: the start of an answer cut off at the output limit
    nudges, head, waits = 0, "", iter(RETRY_WAITS)
    spec = verify.spec_from_instruction(session.instruction, session.workdir)
    calls, rounds, checkpointed, last_prompt = 0, 0, False, 4000
    extra_granted = False  # VERIFY_EXTRA unlocks only after the verifier finds a gap
    await session.log(
        f"verify={VERIFY} budget={MAX_CALLS}+{VERIFY_EXTRA if VERIFY else 0}"
        f" files={len(spec['files'])} dirs={len(spec['dirs'])}"
        f" mcp_servers={len(session.mcp_servers)} mcp_tools={len(gateway.by_name)}"
        f" mcp_mode={gateway.mode} spec={spec}"
    )
    while True:
      budget = MAX_CALLS + (VERIFY_EXTRA if VERIFY and extra_granted else 0)
      if calls >= budget:
        # The base budget can end on a tool-calling turn, before the usual
        # after-a-final-answer check. Check the disk here. If a gap exists and
        # this is the first gap round, unlock VERIFY_EXTRA so the model can act
        # on the feedback.
        time_left = session.time_left()
        if (
            VERIFY
            and not extra_granted
            and VERIFY_EXTRA > 0
            and (time_left is None or time_left > WRAP_UP_SEC)
        ):
          gaps = await verify.check(session, spec)
          if gaps:
            rounds += 1
            extra_granted = True
            await session.log(f"verify round {rounds}: {gaps}")
            messages.append({
                "role": "user",
                "content": verify.gap_message(
                    gaps, MAX_CALLS + VERIFY_EXTRA - calls),
            })
            continue
          await session.log("verify at call cap: OK")
        await session.log(f"call budget reached ({calls})")
        return session.final_message
      await pace(last_prompt)
      left = session.time_left()  # None when the task has no time limit
      if left is not None and left <= 0:
        await session.log("time limit reached before the next model call")
        return session.final_message
      wrap_up = left is not None and left < WRAP_UP_SEC
      if wrap_up and messages[-1:] != [WRAP_UP]:  # asked once, also on a retry
        messages.append(dict(WRAP_UP))
      timeout = None
      if left is not None:
        timeout = max(0.05, left) if wrap_up else max(1.0, left - WRAP_UP_SEC)
      try:  # a call still running when the wrap-up starts is stopped
        reply = await asyncio.wait_for(
            client.chat.completions.create(
                model=MODEL,
                messages=marked(messages),
                tools=tools,
                tool_choice="none" if wrap_up else "auto",
                reasoning_effort=EFFORT,
                max_completion_tokens=MAX_OUTPUT_TOKENS,
            ),
            timeout,
        )
      except asyncio.TimeoutError:
        if wrap_up:
          await session.log("wrap-up model call timed out")
          return session.final_message
        continue
      except openai.APIError as exc:
        # Some providers reject a complex MCP JSON Schema in a function
        # declaration. The catalog path sends no task schemas with the request;
        # switch to it rather than ending the task on that 400.
        if (
            gateway.direct
            and getattr(exc, "status_code", None) == 400
            and not CONTEXT_FULL.search(str(exc))
        ):
          gateway.direct = False
          gateway.mode = "catalog_fallback"
          tools = TOOLS + gateway.tool_specs()
          messages[0]["content"] = SYSTEM.format(
              workdir=session.workdir, mcp=gateway.catalog_prompt())
          await session.log("MCP direct schemas rejected; using catalog mode")
          continue
        if await recover(session, messages, exc, waits, WRAP_UP_SEC):
          continue
        raise
      waits = iter(RETRY_WAITS)
      calls += 1
      if reply.usage:
        last_prompt = (reply.usage.prompt_tokens or 0) + 2000
        _sent.append((time.time(), reply.usage.prompt_tokens or 0))
        details = getattr(reply.usage, "prompt_tokens_details", None)
        await session.usage(
            MODEL,
            reply.usage.prompt_tokens,
            reply.usage.completion_tokens,
            getattr(details, "cached_tokens", 0) or 0,
        )
      message, cut = (
          reply.choices[0].message,
          reply.choices[0].finish_reason == "length",
      )
      text = head + (message.content or "")
      if text:
        # what taskbridge sends if the time runs out first
        session.final_message = text
      # Send the message back as the endpoint returned it: Gemini refuses a tool
      # call that comes back without its thought signature, which is one of the
      # endpoint's own fields.
      turn = message.model_dump(exclude_none=True)
      if wrap_up or not message.tool_calls:
        if VERIFY and not wrap_up and rounds < VERIFY_ROUNDS and not cut:
          gaps = await verify.check(session, spec)
          if gaps:
            rounds += 1
            extra_granted = True
            await session.log(f"verify round {rounds}: {gaps}")
            if message.content:
              messages.append(turn)
            left_calls = MAX_CALLS + VERIFY_EXTRA - calls
            messages.append({"role": "user", "content": verify.gap_message(gaps, left_calls)})
            continue
        if wrap_up or (message.content and not cut) or nudges == MAX_NUDGES:
          return session.final_message
        nudges, head = nudges + 1, text
        if message.content:  # cut off at the output limit
          messages.append(turn)
        messages.append({
            "role": "user",
            "content": (
                "Your reply was cut off; continue where it stopped."
                if cut
                else "Continue the task, and finish with your summary."
            ),
        })
        continue
      nudges, head = 0, ""
      messages.append(turn)
      for call in turn["tool_calls"]:
        await session.log(
            f"{call['function']['name']} {call['function']['arguments'][:200]}"
        )
        content = await run_tool(session, call["function"], gateway)
        messages.append(
            {"role": "tool", "tool_call_id": call["id"], "content": content}
        )
      if left is not None:
        messages[-1][
            "content"
        ] += f"\n[{int(session.time_left() // 60)} minutes left]"
      messages[-1]["content"] += f"\n[model call {calls} of {budget}]"
      if VERIFY and not checkpointed and calls >= int(0.6 * MAX_CALLS):
        checkpointed = True
        gaps = await verify.check(session, spec)
        if gaps:
          await session.log(f"verify checkpoint: {gaps}")
          messages.append({"role": "user", "content": verify.checkpoint_message(gaps, calls, MAX_CALLS)})
          extra_granted = True  # the gap is actionable: unlock the verification calls
  finally:
    await gateway.close()


if __name__ == "__main__":
  taskbridge.run(solve)
