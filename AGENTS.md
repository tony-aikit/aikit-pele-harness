# Agents

Rules for AI agents and people working on this repository. The doctrine follows AIKitLLC/oss-maintainer-agent: dry-run by default, deterministic gates (no LLM judge), every claim tied to evidence.

1. **Evidence only.** A score counts when its `results.json` has `measured=true`. Unmeasured tasks are never averaged in. README numbers change only with a verified result and n per arm.
2. **No secrets.** Do not add repo or Actions secrets, keys or `.env` files. CI runs with no key. A workflow that needs one must be manual-only and name the secret in its header; the owner decides.
3. **$0.** No paid API, no billing change. Free-tier models only unless the owner approves spend.
4. **No competition data.** No gated dev-set content, task files, `artifacts/` or logs.
5. **Agents open pull requests; the owner (or an executor holding the owner's explicit GO) merges.** CI must be green first.
6. **No Kaggle submission and no public posts** without the owner's GO.
7. The goal and hard dates live in `maintainer/goal.json`; see MAINTAINER.md.
