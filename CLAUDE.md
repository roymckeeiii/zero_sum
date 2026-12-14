# zero_sum: rules for agents

This repo is PUBLIC and AGPL-3.0. Anything committed is on the internet at once. Read README.md first.

- No secrets, ever: no keys, tokens, passwords, real email addresses, account ids or message content in code, tests,
  fixtures, commit messages or PR text. Keys come from Doppler project autodev; `.env*` files other than
  `.env.example` are never created or edited (a hook refuses it). Tests use the fakes in `tests/fakes.py`.
- Deploying is not yours: the VM's daily inboxzero-updater installs whatever reaches main. So main must always be
  releasable, and nothing merges without a green local CI run (`python3 $LCI run --repo zero-sum`).
- Inbox Zero compatibility: `inbox-zero.version` names the supported release; `python3 tools/check_upstream.py` compares
  it with the latest. Adapt to changed items in a branch with tests; changes to the VM setup scripts in autodev_manager
  (`ops/inboxzero/`) are a protected path and need their own PR for Roy.
- Mail safety: nothing deletes or changes mail without the user's review step (plans, previews, quarantine, undo
  journal). Don't add a path that acts on mail without it.
- Checks to run and report: `python3 -m unittest discover -s tests`, `node --check app.js`, ruff and mypy per
  pyproject.toml.
- No GitHub Actions workflows. Never merge a pull request without Roy's explicit OK (the dev sprint's batch merge is
  the authorized exception); no force-pushes. One writer per repo at a time.
- Hooks in `.claude/hooks/` come from autodev_common claude_guard; change them there.
- Write for Roy in plain language.
