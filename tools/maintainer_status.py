#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Deterministic, read-only maintainer report (no LLM, no API key, no writes).

Reads maintainer/goal.json and, when the GitHub CLI is available with a token, the repo's
open issues, open PRs and the latest CI run on main. Prints Markdown (the workflow appends it
to the job summary). Exit code is always 0 unless goal.json is unreadable.
"""
import datetime as dt
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GOAL = os.path.join(HERE, "..", "maintainer", "goal.json")
REPO = os.environ.get("GITHUB_REPOSITORY", "tony-aikit/aikit-pele-harness")
STALE_DAYS = 7


def gh(*args):
  try:
    out = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
  except (OSError, subprocess.TimeoutExpired):
    return None
  return json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else None


def days_left(at, now):
  return (dt.datetime.fromisoformat(at) - now).total_seconds() / 86400


def main():
  goal = json.load(open(GOAL))
  now = dt.datetime.now(dt.timezone.utc)
  m = goal["metrics"]["eight_task_average"]
  lines = [f"# Maintainer report: {goal['title']}", f"_{now:%Y-%m-%d %H:%M} UTC · read-only · no LLM_", "", "## Goal",
           f"- Eight-task average: baseline {m['baseline_arm']:.3f} · harness {m['current_harness']:.3f} · "
           f"target >= {m['target']:.3f} (gain needed {m['target'] - m['current_harness']:+.3f})",
           "- Cost: harness <= baseline · Spend: $0 (owner GO required otherwise)", "", "## Hard dates"]
  for d in goal["hard_dates"]:
    left = days_left(d["at"], now)
    flag = "PASSED" if left < 0 else f"{left:.1f} days left"
    lines.append(f"- **{d['name']}**: {d['at']} ({flag}) - {d['rule']}")
    if d.get("status"):
      lines.append(f"  - status: {d['status']}")
  runs = gh("run", "list", "-R", REPO, "--branch", "main", "--workflow", "CI", "--limit", "1", "--json", "conclusion,status,url,headSha")
  lines += ["", "## CI on main"]
  if runs:
    r = runs[0]
    lines.append(f"- latest: {r['status']}/{r.get('conclusion') or '-'} at {r['headSha'][:7]} {r['url']}")
    if r.get("conclusion") not in (None, "", "success"):
      lines.append("- **ACTION: keep CI green. Main is red.**")
  else:
    lines.append("- (unavailable)")
  for kind, title in (("issue", "Open issues"), ("pr", "Open pull requests")):
    items = gh(kind, "list", "-R", REPO, "--state", "open", "--limit", "50", "--json", "number,title,updatedAt,labels,author")
    lines += ["", f"## {title} ({len(items) if items is not None else 'n/a'})"]
    for it in items or []:
      age = (now - dt.datetime.fromisoformat(it["updatedAt"].replace("Z", "+00:00"))).days
      tags = []
      if not it.get("labels"):
        tags.append("needs-label")
      if age >= STALE_DAYS:
        tags.append(f"stale {age}d")
      lines.append(f"- #{it['number']} {it['title'][:80]} ({it['author']['login']}) {' '.join(tags)}")
  lines += ["", "## Duties", "- triage the lists above; keep CI green; propose experiments (hypothesis, cost, stop rule)",
            "- never: secrets, spend, Kaggle submission, public posts"]
  print("\n".join(lines))
  return 0


if __name__ == "__main__":
  try:
    sys.exit(main())
  except (OSError, ValueError, KeyError) as exc:
    print(f"maintainer_status: cannot read goal.json: {exc}", file=sys.stderr)
    sys.exit(1)
