# Agent Maintainer: Kaggle PELE goal

Reuses the maintainer mechanism of **AIKitLLC/oss-maintainer-agent** (read-only, dry-run by default, kill switch, rate cap, no LLM in verdicts) and the CI shape of **AIKitLLC/embabel-agent** (`ci-full.yml`: build job + ArcadeAttest decision gate).

## Goal (machine-readable: `maintainer/goal.json`)
- Raise the **eight-task average** from 0.312 (baseline arm) by **at least +0.05** (target >= 0.362). Current harness: 0.326 (+0.014); this is the verified PR #5 table and does not include the unmeasured PR #6 changes.
- **Cost** at or below baseline (cost proxy -16.6% on the 8-task table). **Spend $0** unless the owner approves.
- **Hard dates:** checkpoint **2026-12-16 17:59 CT** (keep, change or stop the lever) and final submission **2027-01-05 17:59 CT**.

### Checkpoint status
- **The 2026-12-16 17:59 CT checkpoint was missed.** No keep / change / stop decision had been made by then; it is still an open owner decision. This note records the miss, not a decision.
- Evidence at the miss: 0.312 -> 0.326 (+0.014, below the +0.05 bar), cost proxy -16.6%, actual spend $0, n=1 run per arm on 8 dev tasks. PR #6 (task MCP tools + VERIFY_EXTRA unlock) merged after that table and is **unmeasured**.
- Options and RICE are in `docs/research/2026-12-17-rerun-decision.md`: A) keep the harness and do the paired rerun first (recommended); B) submit as-is without a rerun; C) stop/archive. Record the owner's choice here when made.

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
