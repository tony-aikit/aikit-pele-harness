# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Verification-budget tests: gap feedback must be able to unlock extra calls."""
import asyncio
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("MODEL_NAME", "test-model")
os.environ.setdefault("OPENAI_API_KEY", "not-a-real-key")

import serve  # noqa: E402
from local_session import LocalSession  # noqa: E402


def tool_call(command="true", call_id="call_1"):
  return {
      "id": call_id,
      "type": "function",
      "function": {
          "name": "bash",
          "arguments": json.dumps({"command": command}),
      },
  }


class FakeMessage:
  def __init__(self, content=None, tool_calls=None):
    self.content = content
    self.tool_calls = tool_calls

  def model_dump(self, exclude_none=True):
    out = {"role": "assistant"}
    if self.content is not None:
      out["content"] = self.content
    if self.tool_calls:
      out["tool_calls"] = self.tool_calls
    return out


class ScriptedCompletions:
  def __init__(self, script):
    self.script = list(script)
    self.requests = []

  async def create(self, **kwargs):
    # The loop mutates its message list in place; keep the request as sent.
    sent = dict(kwargs)
    sent["messages"] = [dict(message) for message in kwargs["messages"]]
    self.requests.append(sent)
    if not self.script:
      raise AssertionError("the loop made more model requests than scripted")
    message = self.script.pop(0)
    finish = "tool_calls" if message.tool_calls else "stop"
    return SimpleNamespace(
        usage=None,
        choices=[SimpleNamespace(message=message, finish_reason=finish)],
    )


class VerificationBudgetTests(unittest.IsolatedAsyncioTestCase):

  async def run_script(self, script, checks, calls, extra=8):
    workdir = tempfile.mkdtemp(prefix="aikit-budget-")
    session = LocalSession(
        "Write `output/report.md` with the result.",
        workdir, timeout_sec=1200, quiet=True,
    )
    completions = ScriptedCompletions(script)
    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=completions))
    old = (
        serve.client, serve.VERIFY, serve.MAX_CALLS, serve.VERIFY_EXTRA,
        serve.VERIFY_ROUNDS, serve.MIN_INTERVAL, serve.TPM_LIMIT,
    )
    serve.client = fake_client
    serve.VERIFY = True
    serve.MAX_CALLS = calls
    serve.VERIFY_EXTRA = extra
    serve.VERIFY_ROUNDS = 3
    serve.MIN_INTERVAL = 0
    serve.TPM_LIMIT = 10 ** 9
    serve._sent.clear()
    try:
      with mock.patch.object(
          serve.verify, "check", new=mock.AsyncMock(side_effect=checks)
      ) as check:
        result = await serve.solve(session)
    finally:
      (serve.client, serve.VERIFY, serve.MAX_CALLS, serve.VERIFY_EXTRA,
       serve.VERIFY_ROUNDS, serve.MIN_INTERVAL, serve.TPM_LIMIT) = old
    return result, completions.requests, check, session

  async def test_cap_after_tool_turn_checks_unlocks_extra_and_finishes(self):
    script = [
        FakeMessage(tool_calls=[tool_call("true", "call_1")]),
        FakeMessage(tool_calls=[tool_call("true", "call_2")]),
        FakeMessage(content="All delivered."),
    ]
    checks = [
        [],  # checkpoint at call 1: clean
        ["`output/report.md` does not exist"],  # cap at call 2: gap
        [],  # after the extra call: clean
    ]
    result, requests, check, session = await self.run_script(
        script, checks, calls=2)
    self.assertEqual(result, "All delivered.")
    self.assertEqual(len(requests), 3)
    self.assertEqual(check.await_count, 3)
    follow_up = requests[2]["messages"][-1]
    self.assertEqual(follow_up["role"], "user")
    self.assertIn("Result check before finishing", follow_up["content"])
    # The first checkpoint found no gap; the cap check must still grant the
    # extra budget the model just used.
    logs = "\n".join(text for kind, text in session.events if kind == "log")
    self.assertIn("verify round 1", logs)

  async def test_checkpoint_gap_unlocks_the_extra_budget_before_the_cap(self):
    script = [
        FakeMessage(tool_calls=[tool_call("true", "call_1")]),
        FakeMessage(tool_calls=[tool_call("true", "call_2")]),
        FakeMessage(tool_calls=[tool_call("true", "call_3")]),
        FakeMessage(tool_calls=[tool_call("true", "call_4")]),
        FakeMessage(content="Fixed and delivered."),
    ]
    checks = [
        ["`output/report.md` is empty"],  # checkpoint after call 2
        [],  # final check after call 5
    ]
    result, requests, check, _ = await self.run_script(
        script, checks, calls=4, extra=3)
    self.assertEqual(result, "Fixed and delivered.")
    self.assertEqual(len(requests), 5)
    self.assertEqual(check.await_count, 2)
    checkpoint_msg = requests[2]["messages"][-1]
    self.assertEqual(checkpoint_msg["role"], "user")
    self.assertIn("Budget checkpoint", checkpoint_msg["content"])

  async def test_clean_cap_stops_without_a_response(self):
    script = [
        FakeMessage(tool_calls=[tool_call("true", "call_1")]),
        FakeMessage(tool_calls=[tool_call("true", "call_2")]),
    ]
    checks = [[], []]
    result, requests, check, _ = await self.run_script(
        script, checks, calls=2, extra=3)
    self.assertEqual(result, "")
    self.assertEqual(len(requests), 2)
    self.assertEqual(check.await_count, 2)

  async def test_final_answer_gap_unlocks_extra_calls(self):
    script = [
        FakeMessage(content="Not delivered."),
        FakeMessage(content="Done now."),
    ]
    checks = [["`output/report.md` does not exist"], []]
    result, requests, check, _ = await self.run_script(
        script, checks, calls=1, extra=1)
    self.assertEqual(result, "Done now.")
    self.assertEqual(len(requests), 2)
    self.assertEqual(check.await_count, 2)

  async def test_repeated_gaps_cannot_extend_past_the_extra_budget(self):
    script = [
        FakeMessage(tool_calls=[tool_call("true", "call_1")]),
        FakeMessage(content="Last answer."),
    ]
    checks = [
        ["`output/report.md` is missing"],  # checkpoint unlocks extra
        ["`output/report.md` is still missing"],  # final gap, no third call
    ]
    result, requests, check, _ = await self.run_script(
        script, checks, calls=1, extra=1)
    self.assertEqual(result, "Last answer.")
    self.assertEqual(len(requests), 2)
    self.assertEqual(check.await_count, 2)

  async def test_wrap_up_call_is_bounded_and_returns_partial_summary(self):
    workdir = tempfile.mkdtemp(prefix="aikit-wrapup-")
    session = LocalSession(
        "Write `output/report.md`.", workdir, timeout_sec=1200, quiet=True)
    session.time_left = lambda: 0.2  # deterministic: already inside wrap-up
    session.final_message = "partial summary"
    model_calls = []

    async def hang(**kwargs):
      model_calls.append(kwargs)
      await asyncio.sleep(30)

    saved = serve.client, serve.VERIFY, serve.MIN_INTERVAL, serve._sent
    serve.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=hang)))
    serve.VERIFY = False
    serve.MIN_INTERVAL = 0
    serve._sent.clear()
    try:
      result = await asyncio.wait_for(serve.solve(session), timeout=3)
    finally:
      serve.client, serve.VERIFY, serve.MIN_INTERVAL, serve._sent = saved
    self.assertEqual(result, "partial summary")
    self.assertEqual(len(model_calls), 1)
    logs = "\n".join(text for kind, text in session.events if kind == "log")
    self.assertIn("wrap-up model call timed out", logs)

  async def test_pace_does_not_deadlock_when_one_prompt_exceeds_tpm_limit(self):
    old_sent = serve._sent[:]
    serve._sent.clear()
    try:
      with mock.patch.object(serve, "MIN_INTERVAL", 0), \
          mock.patch.object(serve, "TPM_LIMIT", 1):
        await asyncio.wait_for(serve.pace(10 ** 9), timeout=1)
    finally:
      serve._sent[:] = old_sent

  async def test_recover_does_not_sleep_past_the_deadline(self):
    class DummySession:
      def __init__(self):
        self.logs = []

      def time_left(self):
        return 0.5

      async def log(self, text):
        self.logs.append(text)

    session = DummySession()
    retry = await asyncio.wait_for(
        serve.recover(session, [], RuntimeError("boom"), iter([10]), 240),
        timeout=1,
    )
    self.assertFalse(retry)
    self.assertIn("not enough time", "\n".join(session.logs))


if __name__ == "__main__":
  unittest.main()
