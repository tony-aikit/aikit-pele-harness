# AI Kit PELE harness

[![CI](https://github.com/tony-aikit/aikit-pele-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/tony-aikit/aikit-pele-harness/actions/workflows/ci.yml) [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/tony-aikit/aikit-pele-harness/blob/main/notebooks/colab_quickstart.ipynb)

An agent harness for [Physical-Engineering's Last Exam](https://www.kaggle.com/competitions/physical-engineerings-last-exam) (Google · Kaggle), built by **AI Kit LLC**. It is a short tool-calling loop (`bash`, `read_file`, `write_file`, `edit_file`) on the sponsor's minimal sample, plus task-local MCP tools and two scoring additions:

- **Task MCP tools** (`serve.py`): when a task offers local application servers (documents, spreadsheets, email, CAD), the harness lists their tools and puts them in front of the model. Small catalogs are exposed directly as `<server>__<tool>` functions; large catalogs stay behind `mcp_find` and `mcp_call`. A failed MCP server is logged and skipped, not fatal.
- **Result-verification layer** (`verify.py`, MIT): task-agnostic. It reads only the task instruction, finds the deliverable paths it names and, before the agent may finish, checks inside the task folder that each exists, is non-empty and (for zip/xlsx/docx/pptx) is a readable archive with the member names the task asks for. Office files must also hold their standard OOXML parts. Gaps go back to the agent as a short message. A budget checkpoint nudges the agent to write a first complete version if nothing is on disk yet.
- **Call budget and free-tier pacing** (`serve.py`): a fixed model-call budget per task and request/token pacing so the harness runs on free API tiers.
- **Bounded tool and wrap-up flow** (`serve.py`): bash takes an optional timeout capped before the summary window, `write_file` can append a large file in parts, `read_file` describes binary files instead of dumping them, and a model call during wrap-up is bounded by the remaining task time.

It was developed as an entry for the competition ("AI Kit LLC" team). This is a working repo, not a claim of a winning method.

## Results so far (verified, dev subset, one run per arm)

Model `gemini-3.5-flash-lite` (free tier; **not** a competition model); judge `gemini-3.1-flash-lite` (**not** the official Claude Opus 5.5 judge). Baseline = same loop without verification, same call budget. Per-task data, tokens, timings and sanitized run records: [`results/`](results/).

| # | task | baseline | harness (verify on) | Δ | cost proxy baseline / harness |
|---|---|---|---|---|---|
| 1 | fire-test-validation-memo | 1.000 | 0.971 | −0.029 | $0.18 / $0.15 |
| 2 | landscape-sheet-revision | 0.078 | 0.078 | 0.000 | $0.09 / $0.09 |
| 3 | data-hall-mep-routing | 0.000 | 0.000 | 0.000 | $0.23 / $0.22 |
| 4 | wind-diaphragm-shear | 0.070 | 0.033 | −0.037 | $0.26 / $0.22 |
| 5 | foundation-strategy | 0.000 | 0.072 | +0.072 | $0.23 / $0.24 |
| 6 | seismic-diaphragm-shear | 0.170 | 0.182 | +0.012 | $0.25 / $0.21 |
| 7 | footing-settlement-verification | 0.177 | 0.274 | +0.097 | $0.18 / $0.18 |
| 8 | shoring-design-verification (2026-12-13) | 1.000 | 1.000 | 0.000 | $0.33 / $0.15 (−55%) |
| | **Mean over 8 dev tasks** | **0.312** | **0.326** | **+0.014** | **$1.75 / $1.46 (−16.6%)** |

Reading: the verification layer is cheap (cost proxy −16.6% over 8 tasks) and removes the "nothing written to disk" failure, but on a small free-tier model it does **not** move the score enough. Our own bar was +0.05; the 8-task gain is +0.014. N is small (8 tasks, one run per arm) and noisy. For reference the official starter (Pi on Claude Opus 5.5) scores 0.491 on the 29 dev tasks. Actual spend so far: $0.

The table above was measured with `gemini-3.5-flash-lite`. Since 2026-12-18 the default model for new `run_local.py` / Colab batch runs is **`gemini-helium`** (Google's latest recommended Gemini model, free tier); that change is not measured yet and the table is unchanged.

The raw trajectories and deliverables are competition data, so only measurements are published (see [`results/README.md`](results/README.md)). To reproduce the loop without Docker, use the Colab notebook below; it runs the bundled original task, not the competition dev tasks.

### Current optimization candidate (not yet measured)

The verified table above was measured before the next changes, so its numbers are unchanged and do not cover them. Evidence from the 8-task runs found two blockers: (1) `VERIFY_EXTRA` could not unlock when the base call cap ended on a tool call or when the 60% checkpoint found a gap — in fact four primary verify-on runs had a gap checkpoint but never received extra calls, and the two verify-on runs that reached the base call cap scored 0.000 (data-hall-mep-routing) and 0.072 (foundation-strategy; records: `verify_checkpoint=1, verify_rounds=0`, `call_budget_reached=true`); (2) the harness never exposed the task's MCP tools, although the [competition kit](https://github.com/google-research/ple) says 12 dev tasks serve project applications over MCP.

This branch makes gap feedback unlock `VERIFY_EXTRA` once (the checkpoint, the call-cap check and the ordinary final check all trigger it) and adds per-task MCP discovery, direct/catalog exposure and call dispatch. It also adds OOXML validity checks for docx/xlsx/pptx, hardened fallback checks, and the bounded built-in tools noted above. New tests cover these paths. A paired dev rerun on the allowed model is still needed before claiming a score; the 8-task mean above is not evidence for these changes.

## Try it without Docker (Colab or any machine)

The competition runs each task in a Docker container. Colab cannot run Docker, so this repo ships a container-free path that runs the **same `serve.solve` loop** against a temporary folder:

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...            # your own key; Colab: use Secrets
python run_local.py --task tasks/beam-mini              # verification on
python run_local.py --task tasks/beam-mini --no-verify  # baseline arm
```

Or open the notebook with the badge above (`notebooks/colab_quickstart.ipynb`): it installs the two dependencies, clones this repo, reads `GEMINI_API_KEY` from Colab Secrets, runs the bundled task and prints the grade. A run is about 15 model calls. `tasks/beam-mini` is an original beam check written for this repo; it contains no competition data.

**Paired Colab batch (self-dog lane).** For repeated paired smoke runs (`b0` no-verify vs `v1` verify) use the zero-tunnel ephemeral CPU batch: `python tools/colab_batch.py plan`, `DRY_RUN=1 bash scripts/run-colab-batch.sh`, or `GEMINI_API_KEY=... bash scripts/run-colab-batch.sh`. It uses `google-colab-cli` with the same shape as the Embabel self-dog Colab loop: everything runs inside one disposable VM, output streams to the log, the JSON grid downloads to `runs/` (gitignored), and the VM is stopped in a `finally`. No tunnel, no public port, CPU only. Setup, auth, cost notes and a macOS launchd example: [`deploy/colab/README.md`](deploy/colab/README.md).

**Local MCP tools (public-data runs only).** `run_local.py` can attach a local stdio MCP server with `--mcp-server "NAME=COMMAND [ARGS...]"` (repeatable) or a JSON list in `PELE_MCP_SERVERS` (`{name, command, args, env?}` objects). For example: `--mcp-server "rulite=$HOME/.local/bin/rulite-mcp"`. These extra servers exist only on this local path; a competition session still uses only the task-provided servers. The gateway accepts both the task's Streamable-HTTP servers (`url`) and stdio servers (`command`, `args`, optional `env`, `cwd`); a crashed or hung stdio server is skipped and its process is reaped when the run ends. `--out PATH` writes the same result JSON that is printed after `=== RESULT ===`.

**Limits of the no-Docker path:** no isolation (the agent's bash runs as you; use a disposable VM), no competition scoring, and only the bundled task. It demonstrates the agent loop and verification layer; it does not reproduce competition results.

## Run the real competition

Needs Docker, the [competition kit](https://github.com/google-research/ple), the dev tasks (gated Hugging Face dataset; accept its terms yourself) and a model key. Put this folder next to the kit and:

```bash
uv run python -m kit check ../aikit-pele-harness
uv run python eval/run.py ../aikit-pele-harness --tasks <dev-task> --model-base-url <endpoint> --env-file <your.env>
```

`submission.yaml` shows the settings used (`VERIFY=1`, `MAX_CALLS=40`, pacing for the Gemini free tier). Model keys are never stored in this repo.

## CI and maintainer

CI (`.github/workflows/ci.yml`) runs lint, unit tests including a mocked end-to-end run of the agent loop, a notebook structure check, a gitleaks scan and an ArcadeAttest decision gate. No job needs an API key. A read-only daily maintainer report tracks the project goal and hard dates (see [MAINTAINER.md](MAINTAINER.md), [AGENTS.md](AGENTS.md)).

## Files

| File | Purpose |
|---|---|
| `serve.py` | Agent loop, tools, call budget, pacing |
| `verify.py` | Task-agnostic deliverable verification (MIT) |
| `taskbridge.py` | Competition protocol (from the sponsor's sample, Apache-2.0) |
| `local_session.py`, `run_local.py` | Docker-free session and runner |
| `tasks/beam-mini/` | Original demo task with data and reference grader |
| `notebooks/colab_quickstart.ipynb` | Colab quickstart |
| `tools/colab_batch.py`, `scripts/run-colab-batch.sh`, `deploy/colab/` | Zero-tunnel ephemeral Colab CPU batch (plan/run/remote) and docs |
| `tools/`, `maintainer/`, `.github/` | Notebook checker, maintainer report and goal file, CI |
| `tests/` | Offline unit tests (`python -m unittest discover -s tests`) |
| `results/` | Verified per-task results, summary and sanitized run records (measurements only) |

## License and attribution

Copyright © 2026 **AI Kit LLC**. MIT License (see `LICENSE`). `serve.py` and `taskbridge.py` derive from `google-research/ple` `sample_submissions/minimal` (Apache-2.0, Google LLC); the Apache-2.0 text is in `LICENSE-APACHE-2.0.txt` and the split is described in `LICENSE-NOTICE.md`.
