# Results

Verified local results for the AI Kit PELE harness (verification layer on) against the same loop with verification off (baseline). Generated on 2026-12-14 from the run outputs (results.json, trajectories and harness logs).

**Setup.** Model gemini-3.5-flash-lite on the Gemini API free tier (**not** a competition model). Judge gemini-3.1-flash-lite (**not** the official Claude Opus 5.5 judge), so scores are approximate. One run per arm per task (n=1), so run-to-run variance is large. Call budget 40 (+8 for harness verification rounds). Actual spend: **$0.00**.

**Cost proxy.** A hypothetical price at gemini-3.8-flash list rates: (input − cached) × $0.75/M + cached × $0.075/M + output × $3.75/M. It is not money spent.

## Eight paired dev tasks (n=1)

| # | task | baseline | harness | Δ | cost proxy baseline / harness | wall s baseline / harness | steps baseline / harness |
|---|---|---|---|---|---|---|---|
| 1 | fire-test-validation-memo | 1.000 | 0.971 | −0.029 | $0.182 / $0.147 | 627 / 402 | 28 / 20 |
| 2 | landscape-sheet-revision | 0.078 | 0.078 | 0.000 | $0.093 / $0.094 | 282 / 237 | 17 / 18 |
| 3 | data-hall-mep-routing | 0.000 | 0.000 | 0.000 | $0.233 / $0.216 | 740 / 808 | 41 / 42 |
| 4 | wind-diaphragm-shear | 0.070 | 0.033 | −0.037 | $0.261 / $0.224 | 767 / 649 | 31 / 38 |
| 5 | foundation-strategy | 0.000 | 0.072 | +0.072 | $0.225 / $0.242 | 1080 / 712 | 41 / 42 |
| 6 | seismic-diaphragm-shear | 0.170 | 0.182 | +0.012 | $0.251 / $0.210 | 946 / 772 | 39 / 32 |
| 7 | footing-settlement-verification | 0.177 | 0.274 | +0.097 | $0.176 / $0.178 | 440 / 503 | 23 / 31 |
| 8 | shoring-design-verification | 1.000 | 1.000 | 0.000 | $0.326 / $0.147 (−55%) | 814 / 224 | 32 / 15 |
| | **Mean, 8 tasks** | **0.312** | **0.326** | **+0.014** | **$1.748 / $1.457 (−16.6%)** | | |
| | Mean, first 7 tasks | 0.214 | 0.230 | +0.016 | $1.422 / $1.310 (−7.8%) | | |
| | Mean, first 6 tasks | 0.220 | 0.223 | +0.003 | $1.246 / $1.133 (−9.0%) | | |

**Reading.** Our internal bar was a mean gain of at least +0.05 at no more than +30% cost. After 8 tasks the gain is **+0.014, below the bar**; the cost rule is met (−16.6%). The clearest effect of the verification layer is on cost and runtime for some tasks (shoring: same score, −55% cost proxy), not on score. N is small and n=1 per task, so treat all deltas as a smoke-level signal. For reference, the official starter (Pi on Claude Opus 5.5) scores 0.491 on the 29 dev tasks.

## Files

| Path | Content |
|---|---|
| paired-results.csv, paired-results.json | One row per paired task: scores, Δ, cost proxy, tokens (input/cached/output), wall seconds, trajectory steps, start/finish times (CT), model, judge, harness commit |
| summary.json | Setup, cost formula, bar check, aggregates for 6/7/8 tasks, repeats, dropped variant, unmeasured attempts |
| records/index.json | Every exported run with arm, task, measured flag, score and status |
| records/<run_id>/result.json | Per-run record: score, status, tokens, cost proxy, timings, harness commit, harness events (verification on/off, budget, checkpoint/budget events) |
| records/<run_id>/steps.json | Sanitized step index of the trajectory: step number, source, tool names, exit codes, message length |
| build_results.py | Script that produced this folder from the local run outputs (it rewrites this folder, so keep this README outside it when regenerating) |

## What is not published, and why

The competition rules (7.b) forbid redistributing Competition Data to people who have not accepted the rules. Full trajectories contain the task instructions, project documents the agent read, and the agent's deliverables; grader files contain rubric content. So this folder publishes **only measurements**: scores, tokens, timings, tool names and exit codes. Raw trajectories, agent logs, deliverables, task files and grader output stay private. The repository's CI also rejects tracked runs/, artifacts/, dev-tasks/, *.log and *.zip paths.

Unmeasured attempts (task image build failures, evaluator failures, interrupted runs on 2026-12-13) are listed in summary.json and are never averaged in.

## Repeats

| run | task | score | note |
|---|---|---|---|
| baseline n2 | foundation-strategy | 0.000 | repeat |
| harness n2 | foundation-strategy | 0.106 | repeat, graded again from saved deliverables |
| harness n2 | wind-diaphragm-shear | 0.063 | repeat (n1 0.033) |
| content-nudge n1 / n2 | wind-diaphragm-shear | 0.054 / 0.014 | variant dropped, no gain |
| content-nudge n1 / n2 | fire-test-validation-memo | 0.952 / 1.000 | variant dropped, no gain |

## Reproduce

- Docker-free demo of the same agent loop and verification layer: [Colab quickstart](https://colab.research.google.com/github/tony-aikit/aikit-pele-harness/blob/main/notebooks/colab_quickstart.ipynb) or python run_local.py --task tasks/beam-mini (and --no-verify for the baseline). It uses an original bundled task and does not reproduce the competition scores above.
- The competition dev runs need Docker, the [competition kit](https://github.com/google-research/ple) and the gated dev-task dataset (accept its terms yourself): uv run python eval/run.py ../aikit-pele-harness --tasks <dev-task> --model-base-url <endpoint> --env-file <your.env>. Settings are in submission.yaml.
