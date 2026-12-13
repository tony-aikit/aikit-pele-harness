# AI Kit PELE harness

[![CI](https://github.com/tony-aikit/aikit-pele-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/tony-aikit/aikit-pele-harness/actions/workflows/ci.yml) [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/tony-aikit/aikit-pele-harness/blob/main/notebooks/colab_quickstart.ipynb)

An agent harness for [Physical-Engineering's Last Exam](https://www.kaggle.com/competitions/physical-engineerings-last-exam) (Google · Kaggle), built by **AI Kit LLC**. It is a short tool-calling loop (`bash`, `read_file`, `write_file`) on the sponsor's minimal sample, plus two additions:

- **Result-verification layer** (`verify.py`, MIT): task-agnostic. It reads only the task instruction, finds the deliverable paths it names and, before the agent may finish, checks inside the task folder that each exists, is non-empty and (for zip/xlsx/docx) is a readable archive with the member names the task asks for. Gaps go back to the agent as a short message. A budget checkpoint nudges the agent to write a first complete version if nothing is on disk yet.
- **Call budget and free-tier pacing** (`serve.py`): a fixed model-call budget per task and request/token pacing so the harness runs on free API tiers.

It was developed as an entry for the competition ("AI Kit LLC" team). This is a working repo, not a claim of a winning method.

## Results so far (verified, dev subset, one run per arm)

Model `gemini-3.5-flash-lite` (free tier; **not** a competition model); judge `gemini-3.1-flash-lite` (**not** the official Claude Opus 5.5 judge). Baseline = same loop without verification, same call budget.

| | baseline | harness (verify on) |
|---|---|---|
| Mean score over 6 dev tasks | 0.220 | 0.223 (Δ +0.003) |
| seismic-diaphragm-shear | 0.170 | 0.182 |
| Cost proxy (list price, 6 tasks) | $1.245 | $1.133 (−9%) |
| footing-settlement-verification (added 2026-12-13) | 0.177 | 0.274 |
| **Mean score over 7 dev tasks** | **0.214** | **0.230 (Δ +0.016)** |
| Cost proxy (list price, 7 tasks) | $1.421 | $1.310 (−7.8%) |

Reading: the verification layer is cheap and removes the "nothing written to disk" failure, but on a small free-tier model it does **not** move the score enough (our own bar was +0.05; the 7-task gain is +0.016). Samples are n=1 per task and noisy. For reference the official starter (Pi on Claude Opus 5.5) scores 0.491 on the 29 dev tasks. Actual spend so far: $0.

## Try it without Docker (Colab or any machine)

The competition runs each task in a Docker container. Colab cannot run Docker, so this repo ships a container-free path that runs the **same `serve.solve` loop** against a temporary folder:

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...            # your own key; Colab: use Secrets
python run_local.py --task tasks/beam-mini              # verification on
python run_local.py --task tasks/beam-mini --no-verify  # baseline arm
```

Or open the notebook with the badge above (`notebooks/colab_quickstart.ipynb`): it installs the two dependencies, clones this repo, reads `GEMINI_API_KEY` from Colab Secrets, runs the bundled task and prints the grade. A run is about 15 model calls. `tasks/beam-mini` is an original beam check written for this repo; it contains no competition data.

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
| `tools/`, `maintainer/`, `.github/` | Notebook checker, maintainer report and goal file, CI |
| `tests/` | Offline unit tests (`python -m unittest discover -s tests`) |

## License and attribution

Copyright © 2026 **AI Kit LLC**. MIT License (see `LICENSE`). `serve.py` and `taskbridge.py` derive from `google-research/ple` `sample_submissions/minimal` (Apache-2.0, Google LLC); the Apache-2.0 text is in `LICENSE-APACHE-2.0.txt` and the split is described in `LICENSE-NOTICE.md`.
