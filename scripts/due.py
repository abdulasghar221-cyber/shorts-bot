"""Is a post due? Runs before anything is installed (standard library only), so the hourly
check costs about 10 seconds of Actions time when there is nothing to do."""
import json
import os
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def setting(name: str, default: float) -> float:
    m = re.search(rf"^\s*{name}:\s*([\d.]+)", (ROOT / "config.yaml").read_text(encoding="utf-8"), re.M)
    return float(m.group(1)) if m else default


def main() -> None:
    gap = setting("min_gap_hours", 3.5) * 3600
    per_day = setting("max_per_day", 6)
    try:
        uploads = json.loads((ROOT / "state" / "state.json").read_text()).get("uploads", [])
    except (OSError, ValueError):
        uploads = []
    now = time.time()
    last = max(uploads, default=0)
    today = sum(1 for t in uploads if t >= now - 86400)
    due = (now - last >= gap) and today < per_day
    print(f"last upload {(now - last) / 3600:.1f}h ago, {today} in 24h -> due={due}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"due={'true' if due else 'false'}\n")


if __name__ == "__main__":
    main()
