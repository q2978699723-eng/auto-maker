from archives import DEMO, ROOT, sync

if __name__ == "__main__":
    sync(ROOT / "examples" / "aftersales", DEMO, "auto-maker-demo.tar.gz")
