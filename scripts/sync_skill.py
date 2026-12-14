from archives import ROOT, SKILL, sync

if __name__ == "__main__":
    sync(ROOT / "skills" / "dsh-agent-builder", SKILL, "auto-maker-skill.tar.gz")
