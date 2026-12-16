# Auto Maker 5.2.1

A Codex Skill for building business agents from a SPEC or P01–P50. It maps requirements onto the complete [OpenHarness v0.1.9](https://github.com/HKUDS/OpenHarness/releases/tag/v0.1.9) source tree. Review the proposed files, constraints and tests before approving changes. Keep the upstream terminal and setup wizard unless your requirements call for another client.

Download the builder ZIP and its checksum from [Releases](https://github.com/q2978699723-eng/auto-maker/releases). Extract it and run `pwsh -NoProfile -File ./install.ps1`. Use `-Upgrade` for an existing installation and `-Verify` to check it. Start a new Codex conversation and ask `$auto-maker Review SPEC.md against OpenHarness and wait for my approval before implementation.`

To build from this repository with Python 3.10+ run `python -B scripts/restore_snapshot.py` and `python -B scripts/release.py dist`. The first step downloads the pinned GitHub archive and verifies its Git tree. The release ZIP embeds the complete snapshot. Use a dedicated Python environment for builds. See the [development instructions](README.md) and [project protocol](auto-maker/references/full-project.md).

Customized agents ship as a deployment ZIP with a local wheel. Use the included installation steps in a fresh virtual environment, then run `oh setup` and `oh` or use `openh` on Windows PowerShell. Each user supplies their own credentials. Keep the previous environment for rollback.

Use review to compare an existing project with a supplied ZIP. Run partial tests while implementing the approved plan. Preview builds are for testing only. Run acceptance cases against the installed candidate wheel before exporting a release. Verify the actual client and business outcome separately.

Version 5.2 binds normal and fallback tests to the plan. New projects include reviewed receipt checks after approval. Preview and export install the wheel and replay the engine with synthetic responses. Verify live providers and task-specific outcomes separately. Migrate older builds in a separate directory.
