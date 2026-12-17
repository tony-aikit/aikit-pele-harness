#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
#
# Zero-tunnel, ephemeral Google Colab CPU batch runner for the PELE harness.
# Same pattern as the Embabel self-dog Colab loop (AIKitLLC/oss-maintainer-agent):
# allocate one disposable VM with google-colab-cli, run everything INSIDE it,
# stream the output, download the JSON grid, stop the VM in a trap. No tunnel,
# no public port, no GPU. The work itself lives in tools/colab_batch.py.
#
# Usage:
#   DRY_RUN=1 bash scripts/run-colab-batch.sh       # offline plan, no VM, no key
#   GEMINI_API_KEY=... bash scripts/run-colab-batch.sh
#   ARMS=b0,v1 REPEATS=2 bash scripts/run-colab-batch.sh
# See deploy/colab/README.md for auth, launchd scheduling and caveats.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
COLAB_BIN="${COLAB_BIN:-colab}"

if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
  echo "[colab-batch] ERROR: PYTHON_BIN '${PYTHON_BIN}' not found" >&2
  exit 1
fi

ARGS=(
  remote
  --arms "${ARMS:-b0,v1}"
  --repeats "${REPEATS:-1}"
  --max-calls "${MAX_CALLS:-25}"
  --min-interval "${MIN_INTERVAL:-4.5}"
  --verify-extra "${VERIFY_EXTRA:-6}"
  --timeout-min "${TIMEOUT_MIN:-20}"
  --model "${MODEL:-gemini-3.5-flash-lite}"
  --auth "${COLAB_AUTH:-adc}"
  --colab "${COLAB_BIN}"
)
[[ -n "${SESSION:-}" ]] && ARGS+=(--session "${SESSION}")
[[ -n "${OUT:-}" ]] && ARGS+=(--out "${OUT}")
[[ -n "${REF:-}" ]] && ARGS+=(--ref "${REF}")
[[ -n "${BASE_URL:-}" ]] && ARGS+=(--base-url "${BASE_URL}")
[[ -n "${EXEC_TIMEOUT:-}" ]] && ARGS+=(--exec-timeout "${EXEC_TIMEOUT}")
[[ "${KEEP_SESSION:-0}" == "1" ]] && ARGS+=(--keep-session)
[[ "${DRY_RUN:-0}" == "1" ]] && ARGS+=(--dry-run)

if [[ "${DRY_RUN:-0}" != "1" ]]; then
  for cmd in "${COLAB_BIN}" git; do
    if ! command -v "${cmd}" >/dev/null 2>&1; then
      echo "[colab-batch] ERROR: required command '${cmd}' not found on PATH" >&2
      exit 1
    fi
  done
  if [[ -z "${GEMINI_API_KEY:-}" && -z "${OPENAI_API_KEY:-}" ]]; then
    echo "[colab-batch] ERROR: export GEMINI_API_KEY (free tier) or OPENAI_API_KEY on this machine first" >&2
    exit 1
  fi
else
  echo "[colab-batch] DRY_RUN=1: verifying the plan only (no VM is allocated; no key needed)."
fi

cd "${REPO_ROOT}"
exec "${PYTHON_BIN}" "${REPO_ROOT}/tools/colab_batch.py" "${ARGS[@]}"
