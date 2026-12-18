#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Zero-tunnel ephemeral Colab batch for the public beam-mini paired smoke.

Aligned with the Embabel self-dog Colab pattern (AIKitLLC/oss-maintainer-agent):
allocate one disposable Colab VM with google-colab-cli (CPU; no GPU), upload the
committed repo, run the batch INSIDE the VM with streamed output, download the
JSON grid, then stop the VM in a finally block. No tunnel, no public port, no
secret in the repo.

Subcommands:
  plan    print the trial grid (offline; no key, no network)
  run     run the grid on this machine (this is what runs inside the Colab VM)
  remote  orchestrate a disposable Colab VM via google-colab-cli

Examples:
  python tools/colab_batch.py plan --arms b0,v1 --repeats 2
  python tools/colab_batch.py run --arms b0,v1 --repeats 1 --min-interval 0.0
  python tools/colab_batch.py remote --dry-run
  GEMINI_API_KEY=... python tools/colab_batch.py remote --arms b0,v1 --repeats 1

The grid is public smoke evidence on the bundled tasks/beam-mini only. It is
not competition dev-set data and must not be averaged into the README table.
"""
import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REMOTE_DIR = "/content/pele"
REMOTE_OUT_DIR = "out/colab-batch"
REMOTE_GRID = f"{REMOTE_DIR}/{REMOTE_OUT_DIR}/colab-grid.json"
DEFAULT_MODEL = "gemini-helium"
# b0 is the baseline arm (verification off); v1 is the harness (verification on).
ARMS = {"b0": ["--no-verify"], "v1": []}
# Hypothetical paid-tier list rates, USD per 1M tokens (standard). All of these
# models have a free tier; the proxy only exists to compare arms, not spend.
MODEL_PRICES = {
    "gemini-helium": {"input": 1.50, "cached": 0.075, "output": 7.50},
    "gemini-3.8-flash": {"input": 0.75, "cached": 0.075, "output": 3.75},
    "gemini-3.5-flash-lite": {"input": 0.30, "cached": 0.03, "output": 2.50},
}
COST_PROXY_NOTE = "hypothetical paid-tier list rates for the chosen model; not money spent"

_BOOTSTRAP = """import os
import subprocess
import sys


def run(cmd, cwd=None):
    print("[colab-vm] $ " + " ".join(cmd[:4]) + (" ..." if len(cmd) > 4 else ""), flush=True)
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, bufsize=1)
    assert p.stdout is not None
    for line in p.stdout:
        print(line, end="", flush=True)
    rc = p.wait()
    if rc != 0:
        raise SystemExit(rc)


os.makedirs(__REMOTE_DIR__, exist_ok=True)
run(["tar", "-xzf", "/content/pele-repo.tar.gz", "-C", __REMOTE_DIR__, "--strip-components=1"])
run([sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"], cwd=__REMOTE_DIR__)
run([sys.executable, "tools/colab_batch.py"] + __BATCH_ARGS__, cwd=__REMOTE_DIR__)
"""


def parse_arms(value):
  """Accepts 'b0,v1' (comma or spaces) or a list; returns unique arm names."""
  names = (
      [part.strip() for part in value.replace(" ", ",").split(",") if part.strip()]
      if isinstance(value, str)
      else list(value)
  )
  names = list(dict.fromkeys(names))
  if not names:
    raise ValueError("at least one arm is required")
  unknown = [name for name in names if name not in ARMS]
  if unknown:
    raise ValueError(f"unknown arm(s) {unknown}; choose from {', '.join(ARMS)}")
  return names


def trial_plan(arms, repeats):
  """Round-robin: repeat 1 runs every arm, then repeat 2, and so on."""
  if repeats < 1:
    raise ValueError("repeats must be >= 1")
  return [{"arm": arm, "repeat": repeat}
          for repeat in range(1, repeats + 1) for arm in arms]


def cost_proxy(tokens, model=None):
  """Hypothetical list-price cost of these tokens for `model`, or None."""
  price = MODEL_PRICES.get(model or DEFAULT_MODEL)
  if not isinstance(tokens, dict) or price is None:
    return None
  try:
    total_in = float(tokens.get("input", 0) or 0)
    cached = float(tokens.get("cached", 0) or 0)
    out = float(tokens.get("output", 0) or 0)
  except (TypeError, ValueError):
    return None
  usd = (
      max(0.0, total_in - cached) * price["input"] / 1_000_000
      + cached * price["cached"] / 1_000_000
      + out * price["output"] / 1_000_000
  )
  return round(usd, 6)


def summarize(rows):
  """Per-arm aggregates plus the v1-minus-b0 mean-score delta when both exist."""
  per_arm = {}
  arms = list(dict.fromkeys(row["arm"] for row in rows))
  for arm in arms:
    arm_rows = [row for row in rows if row["arm"] == arm]
    scores = [row["score"] for row in arm_rows
              if isinstance(row.get("score"), (int, float))]
    tokens = {"input": 0, "cached": 0, "output": 0, "calls": 0}
    proxies = []
    for row in arm_rows:
      tok = row.get("tokens")
      if isinstance(tok, dict):
        for key in tokens:
          tokens[key] += int(tok.get(key, 0) or 0)
      if row.get("cost_proxy_usd") is not None:
        proxies.append(row["cost_proxy_usd"])
    per_arm[arm] = {
        "n": len(arm_rows),
        "n_scored": len(scores),
        "mean_score": round(sum(scores) / len(scores), 6) if scores else None,
        "total_tokens": tokens,
        "mean_wall_s": round(
            sum(row.get("wall_s") or 0 for row in arm_rows) / len(arm_rows), 1),
        "cost_proxy_usd": round(sum(proxies), 6) if proxies else None,
        "errors": sum(1 for row in arm_rows if row.get("error")),
    }
  summary = {"per_arm": per_arm, "cost_proxy_note": COST_PROXY_NOTE}
  b0, v1 = per_arm.get("b0"), per_arm.get("v1")
  if b0 and v1 and b0["mean_score"] is not None and v1["mean_score"] is not None:
    summary["delta_v1_minus_b0"] = round(v1["mean_score"] - b0["mean_score"], 6)
  return summary


def _run_one_trial(args, trial, index, total, out_dir, env):
  arm, repeat = trial["arm"], trial["repeat"]
  out_path = out_dir / f"{arm}-r{repeat}.json"
  log_path = out_dir / f"{arm}-r{repeat}.log"
  cmd = [
      sys.executable, str(ROOT / "run_local.py"),
      "--task", args.task,
      "--model", args.model,
      "--max-calls", str(args.max_calls),
      "--timeout-min", str(args.timeout_min),
      "--min-interval", str(args.min_interval),
      "--out", str(out_path),
  ]
  cmd += ARMS[arm]
  if getattr(args, "base_url", None):
    cmd += ["--base-url", args.base_url]
  print(f"[batch] trial {index}/{total}: arm={arm} repeat={repeat} -> {out_path}", flush=True)
  started = time.monotonic()
  rc, killed = _stream_trial(
      cmd, ROOT, env, log_path, int(args.timeout_min * 60 + 180),
      prefix=f"[{arm} r{repeat}] ")
  wall = round(time.monotonic() - started, 1)
  result, error = None, None
  if killed:
    error = f"trial timeout after {wall}s"
  elif out_path.exists():
    try:
      result = json.loads(out_path.read_text())
    except (OSError, ValueError) as exc:
      error = f"unreadable result JSON: {exc}"
  else:
    error = f"run_local produced no --out file (exit {rc})"
  if isinstance(result, dict) and result.get("error"):
    error = error or str(result["error"])[:500]
  tokens = result.get("tokens") if isinstance(result, dict) else None
  grade = result.get("grade") if isinstance(result, dict) else None
  score = grade.get("score") if isinstance(grade, dict) else None
  score = float(score) if isinstance(score, (int, float)) else None
  return {
      "arm": arm,
      "repeat": repeat,
      "score": score,
      "verify": result.get("verify") if isinstance(result, dict) else None,
      "wall_s": wall,
      "tokens": tokens,
      "cost_proxy_usd": cost_proxy(tokens, args.model),
      "error": error,
      "returncode": rc,
      "result_path": out_path.name,
      "log_path": log_path.name,
  }


def _stream_trial(cmd, cwd, env, log_path, timeout_sec, prefix):
  """Runs one subprocess, streams its merged output to the console and a log."""
  killed = False
  proc = subprocess.Popen(
      cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE,
      stderr=subprocess.STDOUT, text=True, bufsize=1)
  assert proc.stdout is not None

  def on_timeout():
    nonlocal killed
    killed = True
    try:
      proc.kill()
    except OSError:
      pass

  timer = threading.Timer(timeout_sec, on_timeout)
  timer.daemon = True
  timer.start()
  try:
    with open(log_path, "w") as log:
      for line in proc.stdout:
        log.write(line)
        log.flush()
        print(prefix + line, end="", flush=True)
      return proc.wait(), killed
  finally:
    timer.cancel()


def _print_summary(summary):
  for arm, data in summary.get("per_arm", {}).items():
    print(
        f"[batch] {arm}: n={data['n']} scored={data['n_scored']} "
        f"mean_score={data['mean_score']} errors={data['errors']} "
        f"total_calls={data['total_tokens'].get('calls')} "
        f"mean_wall_s={data['mean_wall_s']} "
        f"cost_proxy_usd={data['cost_proxy_usd']}", flush=True)
  if "delta_v1_minus_b0" in summary:
    print(f"[batch] delta v1 - b0 = {summary['delta_v1_minus_b0']:+.6f}", flush=True)


def run_grid(args):
  try:
    arms, repeats = parse_arms(args.arms), args.repeats
    trials = trial_plan(arms, repeats)
  except ValueError as exc:
    print(f"run: {exc}", file=sys.stderr)
    return 2
  if args.dry_run:
    print(f"task={args.task} model={args.model} max_calls={args.max_calls} repeats={repeats}")
    for number, trial in enumerate(trials, 1):
      verify = "off (baseline)" if trial["arm"] == "b0" else "on (harness)"
      print(f"trial {number}/{len(trials)}: arm={trial['arm']} repeat={trial['repeat']} verify={verify}")
    return 0
  if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY")):
    print("[batch] ERROR: set GEMINI_API_KEY (or OPENAI_API_KEY) on this machine first", file=sys.stderr)
    return 2
  out_dir = Path(args.out_dir).expanduser().resolve()
  out_dir.mkdir(parents=True, exist_ok=True)
  grid_path = Path(args.json_out).expanduser().resolve() if args.json_out else out_dir / "colab-grid.json"
  env = {**os.environ, "VERIFY_EXTRA": str(args.verify_extra)}
  commit = args.commit or os.environ.get("PELE_COMMIT")
  if not commit:
    try:
      done = subprocess.run(
          ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
          capture_output=True, text=True, timeout=10)
      commit = done.stdout.strip() if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
      commit = None
  grid = {
      "kind": "pele-colab-batch",
      "label": "public smoke only: bundled tasks/beam-mini, not competition dev-set evidence",
      "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
      "task": args.task,
      "task_name": Path(args.task).name,
      "model": args.model,
      "harness_commit": commit,
      "arms": arms,
      "repeats": repeats,
      "settings": {
          "max_calls": args.max_calls,
          "verify_extra": args.verify_extra,
          "min_interval": args.min_interval,
          "timeout_min": args.timeout_min,
      },
      "rows": [],
      "summary": {},
  }
  if getattr(args, "base_url", None):
    grid["settings"]["base_url"] = args.base_url
  for index, trial in enumerate(trials, 1):
    row = _run_one_trial(args, trial, index, len(trials), out_dir, env)
    grid["rows"].append(row)
    grid["summary"] = summarize(grid["rows"])
    grid["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    grid_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = grid_path.with_suffix(grid_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(grid, indent=2) + "\n")
    os.replace(tmp_path, grid_path)
  _print_summary(grid["summary"])
  print(f"[batch] grid -> {grid_path}", flush=True)
  return 0


def _bootstrap_sources(batch_args):
  return (
      _BOOTSTRAP
      .replace("__REMOTE_DIR__", repr(REMOTE_DIR))
      .replace("__BATCH_ARGS__", repr(batch_args))
  )


def remote_command(args):
  try:
    arms = parse_arms(args.arms)
    trials = trial_plan(arms, args.repeats)
  except ValueError as exc:
    print(f"remote: {exc}", file=sys.stderr)
    return 2
  now = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
  out_path = Path(args.out).expanduser() if args.out else ROOT / "runs" / f"colab-batch-{now}.json"
  session = args.session or f"pele-batch-{now}"
  key_name = ("GEMINI_API_KEY" if os.environ.get("GEMINI_API_KEY")
              else "OPENAI_API_KEY" if os.environ.get("OPENAI_API_KEY") else None)
  try:
    done = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", args.ref],
        capture_output=True, text=True, timeout=10)
    commit = done.stdout.strip() if done.returncode == 0 else None
  except (OSError, subprocess.SubprocessError):
    commit = None
  exec_timeout = args.exec_timeout or max(900, int(args.timeout_min * 60 + 900))
  colab = args.colab or os.environ.get("COLAB_BIN") or shutil.which("colab")
  if args.dry_run:
    print("[remote] DRY RUN — no VM, no network, no key needed", flush=True)
    print(f"[remote] session={session} auth={args.auth} ref={args.ref} commit={commit or '?'}")
    print(f"[remote] task={args.task} model={args.model} arms={','.join(arms)}")
    for number, trial in enumerate(trials, 1):
      print(f"[remote] trial {number}/{len(trials)}: arm={trial['arm']} repeat={trial['repeat']}")
    print(f"[remote] exec_timeout={exec_timeout}s (no-output deadline for colab exec)")
    print(f"[remote] grid would download to: {out_path}")
    print("[remote] steps: colab new (CPU, no GPU) -> colab upload -> colab exec (streamed)"
          " -> colab download -> colab stop (finally)")
    return 0
  if not colab:
    print("[remote] ERROR: google-colab-cli 'colab' not found (pip install google-colab-cli,"
          " or pass --colab /path/to/colab)", file=sys.stderr)
    return 2
  if not key_name:
    print("[remote] ERROR: set GEMINI_API_KEY (free tier) or OPENAI_API_KEY on this machine first",
          file=sys.stderr)
    return 2
  key_value = os.environ[key_name]
  tmp = Path(tempfile.mkdtemp(prefix="pele-colab-batch-"))
  archive = tmp / "pele-repo.tar.gz"
  bootstrap = tmp / "run_in_colab.py"
  base = [colab, f"--auth={args.auth}"]
  allocated = False
  try:
    archived = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "--format=tar.gz", "--prefix=repo/",
         "-o", str(archive), args.ref],
        capture_output=True, text=True)
    if archived.returncode != 0:
      raise RuntimeError(f"git archive failed: {(archived.stderr or archived.stdout).strip()[:400]}")
    batch_args = [
        "run",
        "--task", args.task, "--arms", ",".join(arms), "--repeats", str(args.repeats),
        "--max-calls", str(args.max_calls), "--min-interval", str(args.min_interval),
        "--verify-extra", str(args.verify_extra), "--timeout-min", str(args.timeout_min),
        "--model", args.model, "--out-dir", REMOTE_OUT_DIR,
    ]
    if args.base_url:
      batch_args += ["--base-url", args.base_url]
    if commit:
      batch_args += ["--commit", commit]
    bootstrap.write_text(_bootstrap_sources(batch_args))

    allocated = True
    print(f"[remote] allocating ephemeral CPU Colab VM (session {session}) ...", flush=True)
    res = subprocess.run(base + ["new", "-s", session], capture_output=True, text=True)
    if res.returncode != 0:
      raise RuntimeError(f"colab new failed: {(res.stderr or res.stdout).strip()[:400]}")
    print(f"[remote] uploading {archive.name} ...", flush=True)
    res = subprocess.run(
        base + ["upload", "-s", session, str(archive), "/content/pele-repo.tar.gz"],
        capture_output=True, text=True)
    if res.returncode != 0:
      raise RuntimeError(f"colab upload failed: {(res.stderr or res.stdout).strip()[:400]}")

    exec_cmd = base + [
        "exec", "-s", session, "--timeout", str(exec_timeout), "-f", str(bootstrap),
        "--env", f"{key_name}={key_value}",
    ]
    if commit:
      exec_cmd += ["--env", f"PELE_COMMIT={commit}"]
    print(f"[remote] running batch inside Colab (streamed, exec timeout {exec_timeout}s) ...",
          flush=True)
    res = subprocess.run(exec_cmd)
    if res.returncode != 0:
      print(f"[remote] warning: colab exec exited {res.returncode}; still trying to download the grid",
            file=sys.stderr, flush=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        base + ["download", "-s", session, REMOTE_GRID, str(out_path)],
        capture_output=True, text=True)
    if res.returncode != 0:
      raise RuntimeError(f"colab download failed: {(res.stderr or res.stdout).strip()[:400]}")
    print(f"[remote] grid downloaded -> {out_path}", flush=True)
    try:
      with open(out_path) as fh:
        _print_summary(json.load(fh).get("summary", {}))
    except (OSError, ValueError):
      pass
    return 0
  except Exception as exc:  # noqa: BLE001 - CLI boundary: report and stop the VM
    print(f"[remote] ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 1
  finally:
    if allocated and not args.keep_session:
      print(f"[remote] stopping Colab session {session} ...", flush=True)
      try:
        subprocess.run(base + ["stop", "-s", session], capture_output=True, text=True, timeout=120)
      except (OSError, subprocess.SubprocessError) as exc:
        print(f"[remote] warning: could not stop session: {exc}", file=sys.stderr)
    elif allocated:
      print(f"[remote] KEEPING session {session} (--keep-session); stop it with:"
            f" colab --auth={args.auth} stop -s {session}", flush=True)
    shutil.rmtree(tmp, ignore_errors=True)


def _add_grid_options(parser, model=True):
  parser.add_argument("--task", default="tasks/beam-mini",
                      help="task folder relative to the repo root (default: tasks/beam-mini)")
  parser.add_argument("--arms", default="b0,v1", help="comma-separated arms: b0 (no-verify) and/or v1 (verify)")
  parser.add_argument("--repeats", type=int, default=1, help="repeats per arm (default 1)")
  parser.add_argument("--max-calls", type=int, default=25, help="model-call budget per trial")
  parser.add_argument("--min-interval", type=float, default=4.5,
                      help="seconds between model calls (free-tier pacing)")
  parser.add_argument("--verify-extra", type=int, default=6, help="VERIFY_EXTRA budget passed to run_local.py")
  parser.add_argument("--timeout-min", type=float, default=20, help="per-trial time limit in minutes")
  if model:
    parser.add_argument("--model", default=os.environ.get("MODEL_NAME", DEFAULT_MODEL))
    parser.add_argument("--base-url", default=None, help="optional OpenAI-compatible endpoint for a local mock/test")


def build_parser():
  parser = argparse.ArgumentParser(
      description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  subs = parser.add_subparsers(dest="command", required=True)

  plan = subs.add_parser("plan", help="print the trial grid (offline)")
  _add_grid_options(plan)
  plan.set_defaults(func=run_grid, dry_run=True, out_dir="runs/colab-batch",
                    json_out=None, commit=None)

  run = subs.add_parser("run", help="run the grid on this machine / inside the Colab VM")
  _add_grid_options(run)
  run.add_argument("--out-dir", default="runs/colab-batch", help="where trial JSON/log files go")
  run.add_argument("--json-out", default=None, help="grid JSON path (default: <out-dir>/colab-grid.json)")
  run.add_argument("--commit", default=None, help="harness commit recorded in the grid")
  run.add_argument("--dry-run", action="store_true", help="print the plan and exit without running trials")
  run.set_defaults(func=run_grid)

  remote = subs.add_parser("remote", help="orchestrate a disposable Colab VM via google-colab-cli")
  _add_grid_options(remote)
  remote.add_argument("--out", default=None, help="local grid path (default: runs/colab-batch-<UTC>.json)")
  remote.add_argument("--session", default=None, help="Colab session name (default: pele-batch-<UTC>)")
  remote.add_argument("--auth", default=os.environ.get("COLAB_AUTH", "adc"), help="google-colab-cli --auth value")
  remote.add_argument("--colab", default=None, help="path to the colab CLI (default: COLAB_BIN or PATH)")
  remote.add_argument("--ref", default="HEAD", help="git ref to archive and upload (default HEAD)")
  remote.add_argument("--exec-timeout", type=int, default=None,
                      help="colab exec no-output timeout in seconds (default: timeout-min*60+900)")
  remote.add_argument("--keep-session", action="store_true",
                      help="do not stop the Colab session (default: always stop in finally)")
  remote.add_argument("--dry-run", action="store_true", help="print the plan/commands without a VM")
  remote.set_defaults(func=remote_command)
  return parser


def main(argv=None):
  args = build_parser().parse_args(argv)
  return args.func(args)


if __name__ == "__main__":
  sys.exit(main())
