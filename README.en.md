# Auto Maker 4.2.0

The primary engineering workflow starts from the complete Hermes Agent v1.0.3 source snapshot. It supports project-wide code changes, test receipts and source releases. Standalone Codex skill generation remains available. Each recipient can install the resulting business ZIP independently. Review the publisher's SHA-256 and the included code before installation.

Extract the release, open PowerShell 7 in the extracted directory, and run these commands.

```powershell
pwsh -NoProfile -File ./install.ps1
pwsh -NoProfile -File ./install.ps1 -Verify
```

Sign in to a Codex client with local skills enabled. Start a new conversation and ask “$auto-maker Build a reusable ticket handoff assistant from pasted notes only. Ask for missing issues, never contact customers, and generate a tested team ZIP.”

The default skills root is `$HOME/.agents/skills`. Pass the same `-InstallDir` for all operations when using a custom root. Use `-Upgrade` from a newer release, `-Rollback` for the latest backup, or `-Uninstall` to remove the installed copy. Backups are stored outside the skills root. Review release contents for sensitive data before sharing.

See the [project guide](README.md) for examples, build commands, and the optional Python CLI. The CLI retains DSH preset and Python plugin workflows under `dsh-agent-builder`. Engineering mode turns 50 product decisions into code and tests with Codex. Project management needs Python 3.10+. Use Python 3.14 and the upstream dependency instructions to run the host. Its source snapshot is separate from any deployed service. Lightweight packages need only PowerShell 7 and Codex. Native Windows validation is still pending. See the [test report](docs/4.1完整源码验收.md) for the original full-source workflow. See [local agent setup](auto-maker/references/chat.md) for version 4.2.
