# Google Colab batch — zero-tunnel, ephemeral, CPU

This is the PELE harness sibling of the **Embabel self-dog Colab loop** in
`AIKitLLC/oss-maintainer-agent` (`scripts/run-colab-rul-batch.sh` +
`deploy/colab/README.md`). Same shape: allocate one disposable Colab VM with
`google-colab-cli`, do all the work INSIDE it, stream the output, and stop the
VM in a cleanup block. No tunnel, no public port, and **no GPU** — the PELE
harness only calls an LLM API, so a CPU runtime is enough.

The interactive browser lane stays in [`notebooks/colab_quickstart.ipynb`](../../notebooks/colab_quickstart.ipynb).
This batch lane is for repeatable, paired smoke runs.

## Why

- **Repeatable evidence.** One command runs a plan × arms × repeats grid on
  `tasks/beam-mini` and writes a JSON grid with per-trial score, tokens, wall
  time, error and a per-arm summary (mean score, delta).
- **Colab ToS safety.** No tunnel or public port is exposed. The VM only makes
  outbound calls; the model key is passed to `colab exec --env` and is never
  written to the repo or a notebook.
- **Bounded compute.** `colab stop -s <our session>` runs in `finally` on
  success, failure or Ctrl-C. CPU runtime still draws a little CU (the
  community estimate is ~0.07 CU/h, not official); there is never a `--gpu`
  flag here.

## What one run does

1. `tools/colab_batch.py remote` archives the committed repo at `--ref`
   (default `HEAD`) with `git archive` — uncommitted changes are NOT sent.
2. Allocates one CPU Colab session `pele-batch-<UTC>` with
   `colab --auth=adc new -s ...`.
3. Uploads the archive; a small bootstrap extracts it to `/content/pele`,
   installs `requirements.txt`, then runs `tools/colab_batch.py run` **inside
   the VM**.
4. Each trial is a `run_local.py` subprocess with `--out`:
   - `b0` = baseline, `--no-verify`
   - `v1` = verification on (default harness)
   - trials run repeat by repeat: repeat 1 runs every arm, then repeat 2, ...
   - output tees line-by-line to console + a per-trial log; the grid is
     rewritten after every trial, so a crash keeps earlier rows.
5. Downloads `/content/pele/out/colab-batch/colab-grid.json` to
   `runs/colab-batch-<UTC>.json` (gitignored), prints the summary, then stops
   the session in `finally`.

## Prerequisites (owner machine only)

- `google-colab-cli` on PATH (`pip install google-colab-cli` or `uv tool install`).
- Google auth for the CLI: either `--auth=adc` (default) with ADC that includes
  the Colab scope, e.g.

  ```bash
  gcloud auth application-default login \
    --scopes=openid,https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/colaboratory
  ```

  or use `COLAB_AUTH=oauth2` for the interactive CLI OAuth flow.
- A **free-tier** `GEMINI_API_KEY` exported in the shell (or `OPENAI_API_KEY`
  for another OpenAI-compatible endpoint). Never put the value in the repo,
  a workflow or a plist.
- For the local orchestrator: Python 3.10+ (stdlib only). The Colab VM runs
  `pip install -r requirements.txt` itself. Set `PYTHON_BIN` if `python3` is
  not the right local interpreter.

## Commands

```bash
# Offline: no VM, no key, no network
python tools/colab_batch.py plan --arms b0,v1 --repeats 2
DRY_RUN=1 bash scripts/run-colab-batch.sh

# Live ephemeral batch: 1 CPU VM, 2 arms × 1 repeat, auto-stop
GEMINI_API_KEY=... bash scripts/run-colab-batch.sh

# Or with the Python entry point directly
GEMINI_API_KEY=... python tools/colab_batch.py remote --arms b0,v1 --repeats 2 \
  --max-calls 25 --min-interval 4.5 --out runs/colab-batch.json

# Same grid on this machine (what runs inside the VM; add --base-url for a mock)
GEMINI_API_KEY=... python tools/colab_batch.py run --arms b0,v1 --repeats 1 \
  --out-dir runs/local-smoke --min-interval 0.0 --max-calls 3
```

Useful env knobs for the shell wrapper: `ARMS`, `REPEATS`, `MAX_CALLS`,
`MIN_INTERVAL`, `VERIFY_EXTRA`, `TIMEOUT_MIN`, `MODEL`, `COLAB_AUTH`, `REF`,
`OUT`, `SESSION`, `KEEP_SESSION=1`, `EXEC_TIMEOUT`. `BASE_URL` points trials at
an OpenAI-compatible mock endpoint.

### Reading the grid

`runs/colab-batch-*.json` contains `rows` (arm, repeat, score, verify,
wall_s, tokens, cost_proxy_usd, error) and `summary.per_arm` (n, n_scored,
mean_score, total_tokens, errors, cost_proxy_usd, delta_v1_minus_b0).
`cost_proxy_usd` is the same hypothetical list-price formula as
`results/README.md` — it is **not money spent**.

**This is public smoke evidence on the bundled `tasks/beam-mini` only.** It is
not competition dev data and must not be averaged into the README results
table (AGENTS.md #1/#4). Per-trial files stay in the VM; use
`KEEP_SESSION=1` to inspect them with `colab ls` / `colab download` before you
stop the session yourself.

## Safety and cost

- The key is passed only as a `colab exec --env` argument to the disposable
  VM; it is not printed by the runner (dry-run never needs it).
- Cleanup runs in `finally`; if the local process is SIGKILLed, check
  `colab --auth=adc sessions` and stop only the session named in the output.
- `--keep-session` / `KEEP_SESSION=1` is for debugging; stop the VM yourself.
- Check `colab --auth=adc usage` before and after a live run if you want to
  see the CU cost. No GPU is requested.

## macOS launchd schedule (optional, owner machine)

The Embabel self-dog runs a launchd schedule; this example is the same idea.
Copy the two examples out of the repo (they contain absolute paths only):

```bash
mkdir -p ~/.local/bin
cp deploy/colab/run-pele-colab-batch-cron.sh.example ~/.local/bin/run-pele-colab-batch-cron.sh
cp deploy/colab/com.aikitllc.pele-colab-batch.plist.example \
  ~/Library/LaunchAgents/com.aikitllc.pele-colab-batch.plist
chmod 700 ~/.local/bin/run-pele-colab-batch-cron.sh
# edit the /path/to/... entries and the GEMINI_API_KEY lookup, then:
plutil -lint ~/Library/LaunchAgents/com.aikitllc.pele-colab-batch.plist
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.aikitllc.pele-colab-batch.plist
launchctl kickstart -k "gui/$(id -u)/com.aikitllc.pele-colab-batch"
# later: launchctl bootout "gui/$(id -u)/com.aikitllc.pele-colab-batch"
```

The example schedule is 08:17 and 20:17 local time. The wrapper reads the key
from your own secret store (the example uses the macOS keychain item used
locally); never put the literal key in the plist. logs: `/tmp/pele-colab-batch.log`.

## Alignment with the Embabel self-dog Colab batch

| Embabel self-dog Colab (`oss-maintainer-agent`) | PELE harness |
|---|---|
| `colab new/exec/stop` via `google-colab-cli` | same (`tools/colab_batch.py remote`) |
| zero tunnel, no public port; run inside VM | same |
| `trap cleanup EXIT` stops the VM | `try/finally` stop in `remote_command` |
| streams subprocess output live | `_stream_trial` tees console + log line-by-line |
| 6-hour macOS launchd schedule | plist + wrapper examples (twice daily) |
| GPU T4 for its local LLM server | **CPU only**; PELE calls a hosted LLM API |
| issue-claim layer for parallel lanes | not copied: PELE has one owner-run Colab lane today. If a second lane is added, reuse the `arcade-claim` issue pattern. |

## Verification status

- Offline tests: `tests/test_colab_batch.py` (plan, summary, fake-model run
  through real subprocesses, remote dry-run, failure cleanup with mocked CLI).
- `DRY_RUN=1 bash scripts/run-colab-batch.sh` passes with no key and no VM.
- **A live Colab pilot has not been run from this checkout**: there were no
  valid Google ADC/OAuth credentials on the machine when this was written.
  Run the dry-run first, then the live command above on a machine with auth.
