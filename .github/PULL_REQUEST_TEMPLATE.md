## What and why
<!-- One or two lines. For a harness experiment: hypothesis, expected gain, cost estimate, stop rule. -->

## Evidence
<!-- Test names or results.json paths. Only verified numbers: measured=true results; n per arm stated. -->

## Checklist
- [ ] CI is green (lint, tests, notebook check, gitleaks, decision gate)
- [ ] No secrets, keys, `.env`, competition data, `artifacts/` or logs added
- [ ] No spend; no change that needs a new API key or repo secret
- [ ] Cost vs baseline stated (the goal: harness cost <= baseline)
- [ ] README numbers changed only with a verified results.json
