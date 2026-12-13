# Agent Maintainer: Kaggle PELE goal

Reuses the maintainer mechanism of **AIKitLLC/oss-maintainer-agent** (read-only, dry-run by default, kill switch, rate cap, no LLM in verdicts) and the CI shape of **AIKitLLC/embabel-agent** (`ci-full.yml`: build job + ArcadeAttest decision gate).

## Goal (machine-readable: `maintainer/goal.json`)
- Raise the **six-task average** from 0.220 (baseline arm) by **at least +0.05** (target >= 0.270). Current harness: 0.223 (+0.003).
- **Cost** at or below baseline. **Spend $0** unless the owner approves.
- **Hard dates:** checkpoint **2026-12-16 17:59 CT** (keep, change or stop the lever) and final submission **2027-01-05 17:59 CT**.

## Duties
1. **Triage** issues and PRs: label, ask for evidence, flag stale items (7+ days).
2. **Keep CI green**: a red main is the first thing to fix.
3. **Propose experiments** (issue template "Harness experiment proposal"): hypothesis, cost estimate, stop rule.

## How it runs
| Piece | What it does | Needs |
|---|---|---|
| `.github/workflows/maintainer.yml` | Daily read-only report to the job summary: goal, days to each date, CI on main, open issues/PRs needing triage | nothing (default read-only token) |
| `.github/workflows/ci.yml` | lint, tests (incl. mocked end-to-end), notebook check, gitleaks, ArcadeAttest gate | nothing |
| Owner's maintainer routine (Grok Bot / AI Kit Studio) | Reads the report, triages, opens experiment PRs, runs benchmarks on the owner's machine | owner's own keys, never in this repo |

Kill switch: repository variable `MAINTAINER_KILL=true` (or 1, yes) stops the scheduled report; disabling the workflow also works.

## Optional, not enabled: LLM-driven proposer
Would need the repository secret `GEMINI_API_KEY`. Adding a secret is an owner decision; until then proposals come from the owner's routine.
