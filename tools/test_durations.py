"""Write tests/durations.json from a pytest run with --durations=0, so CI can split the suite into parts of about
equal length (see tests/conftest.py).

    python -m pytest -q --durations=0 | tee /tmp/run.log
    python tools/test_durations.py /tmp/run.log
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

LINE = re.compile(r"^\s*([0-9.]+)s\s+(?:setup|call|teardown)\s+(tests/[^:\s]+\.py)")


def main(log: str) -> None:
    per = defaultdict(float)
    for ln in Path(log).read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE.match(ln)
        if m:
            per[m.group(2)] += float(m.group(1))
    if not per:
        sys.exit("no --durations=0 lines found in " + log)
    out = Path(__file__).resolve().parent.parent / "tests" / "durations.json"
    out.write_text(json.dumps({k: round(v, 1) for k, v in sorted(per.items())}, indent=1) + "\n", encoding="utf-8")
    print(f"{len(per)} files, {sum(per.values()) / 60:.1f} minutes in all -> {out}")


if __name__ == "__main__":
    main(sys.argv[1])
