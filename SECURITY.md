# Security

- This repository never contains model keys, tokens, `.env` files, competition data, task artifacts or run logs. CI blocks them (gitleaks on history and tree, plus a tracked-file guard).
- Use your own Gemini key through Colab Secrets or an environment variable. Never commit it.
- The Docker-free runner executes the agent's shell commands without isolation. Use a disposable VM.
- Report a problem by opening a GitHub issue without secrets in it, or contact AI Kit LLC via https://ai-kit.net.
