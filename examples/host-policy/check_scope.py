"""Compare all shipped blobs against the bundled pristine archive; run in project/source."""
import hashlib
from pathlib import Path
import sys
import zipfile

allowed = {"agent/iteration_budget.py", "agent/memory_caller_scope.py", "agent/retry_utils.py"}
changed = set()
with zipfile.ZipFile(sys.argv[1]) as upstream:
    if len(upstream.infolist()) != 31253:
        sys.exit("incomplete base")
    for item in upstream.infolist():
        if upstream.read(item) != Path(item.filename).read_bytes():
            changed.add(item.filename)
if changed != allowed:
    sys.exit("unexpected source delta")
if Path("check_policy.py").read_bytes() != Path(__file__).with_name("check_policy.py").read_bytes():
    sys.exit("wrong test file")
print("31,250 unchanged upstream files, 3 modified files and 1 new acceptance script")
